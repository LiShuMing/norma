//! Zero-dependency SHA-256 hashing, content-addressed blob storage, and
//! integrity-verified offline transfer envelopes (`contracts/envelope-v1.schema.json`).

use std::collections::hash_map::RandomState;
use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::hash::{BuildHasher, Hasher};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::contracts::is_valid_rfc3339;
use crate::error::{NormaError, Result};
use crate::jobs::atomic_write_text;
use crate::json::JsonValue;

/// Supported [`Envelope`] schema version (`1`).
pub const ENVELOPE_SCHEMA_VERSION: i64 = 1;

static BLOB_TMP_SEQ: AtomicU64 = AtomicU64::new(0);

const SHA256_K: [u32; 64] = [
    0x428a_2f98,
    0x7137_4491,
    0xb5c0_fbcf,
    0xe9b5_dba5,
    0x3956_c25b,
    0x59f1_11f1,
    0x923f_82a4,
    0xab1c_5ed5,
    0xd807_aa98,
    0x1283_5b01,
    0x2431_85be,
    0x550c_7dc3,
    0x72be_5d74,
    0x80de_b1fe,
    0x9bdc_06a7,
    0xc19b_f174,
    0xe49b_69c1,
    0xefbe_4786,
    0x0fc1_9dc6,
    0x240c_a1cc,
    0x2de9_2c6f,
    0x4a74_84aa,
    0x5cb0_a9dc,
    0x76f9_88da,
    0x983e_5152,
    0xa831_c66d,
    0xb003_27c8,
    0xbf59_7fc7,
    0xc6e0_0bf3,
    0xd5a7_9147,
    0x06ca_6351,
    0x1429_2967,
    0x27b7_0a85,
    0x2e1b_2138,
    0x4d2c_6dfc,
    0x5338_0d13,
    0x650a_7354,
    0x766a_0abb,
    0x81c2_c92e,
    0x9272_2c85,
    0xa2bf_e8a1,
    0xa81a_664b,
    0xc24b_8b70,
    0xc76c_51a3,
    0xd192_e819,
    0xd699_0624,
    0xf40e_3585,
    0x106a_a070,
    0x19a4_c116,
    0x1e37_6c08,
    0x2748_774c,
    0x34b0_bcb5,
    0x391c_0cb3,
    0x4ed8_aa4a,
    0x5b9c_ca4f,
    0x682e_6ff3,
    0x748f_82ee,
    0x78a5_636f,
    0x84c8_7814,
    0x8cc7_0208,
    0x90be_fffa,
    0xa450_6ceb,
    0xbef9_a3f7,
    0xc671_78f2,
];

const SHA256_INIT: [u32; 8] = [
    0x6a09_e667,
    0xbb67_ae85,
    0x3c6e_f372,
    0xa54f_f53a,
    0x510e_527f,
    0x9b05_688c,
    0x1f83_d9ab,
    0x5be0_cd19,
];

/// Streaming FIPS 180-4 SHA-256 hasher with zero external dependencies.
#[derive(Debug, Clone)]
struct Sha256 {
    state: [u32; 8],
    buf: [u8; 64],
    buf_len: usize,
    total_bits: u64,
}

impl Sha256 {
    fn new() -> Self {
        Self {
            state: SHA256_INIT,
            buf: [0; 64],
            buf_len: 0,
            total_bits: 0,
        }
    }

    fn update(&mut self, mut data: &[u8]) {
        self.total_bits = self.total_bits.wrapping_add((data.len() as u64) * 8);
        if self.buf_len > 0 {
            let take = (64 - self.buf_len).min(data.len());
            self.buf[self.buf_len..self.buf_len + take].copy_from_slice(&data[..take]);
            self.buf_len += take;
            data = &data[take..];
            if self.buf_len == 64 {
                let block = self.buf;
                self.compress(&block);
                self.buf_len = 0;
            }
        }
        while data.len() >= 64 {
            let mut block = [0u8; 64];
            block.copy_from_slice(&data[..64]);
            self.compress(&block);
            data = &data[64..];
        }
        if !data.is_empty() {
            self.buf[..data.len()].copy_from_slice(data);
            self.buf_len = data.len();
        }
    }

    fn finalize_hex(mut self) -> String {
        let total_bits = self.total_bits;
        self.buf[self.buf_len] = 0x80;
        self.buf_len += 1;
        if self.buf_len > 56 {
            self.buf[self.buf_len..64].fill(0);
            let block = self.buf;
            self.compress(&block);
            self.buf_len = 0;
        }
        self.buf[self.buf_len..56].fill(0);
        self.buf[56..64].copy_from_slice(&total_bits.to_be_bytes());
        let block = self.buf;
        self.compress(&block);

        let mut hex = String::with_capacity(64);
        for word in self.state {
            hex.push_str(&format!("{word:08x}"));
        }
        hex
    }

    fn compress(&mut self, block: &[u8; 64]) {
        let mut w = [0u32; 64];
        for (i, chunk) in block.chunks_exact(4).enumerate() {
            w[i] = u32::from_be_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }

        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = self.state;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = h
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(SHA256_K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);

            h = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }

        self.state[0] = self.state[0].wrapping_add(a);
        self.state[1] = self.state[1].wrapping_add(b);
        self.state[2] = self.state[2].wrapping_add(c);
        self.state[3] = self.state[3].wrapping_add(d);
        self.state[4] = self.state[4].wrapping_add(e);
        self.state[5] = self.state[5].wrapping_add(f);
        self.state[6] = self.state[6].wrapping_add(g);
        self.state[7] = self.state[7].wrapping_add(h);
    }
}

/// Return the lowercase hexadecimal SHA-256 digest of `data`.
pub fn sha256_bytes(data: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(data);
    hasher.finalize_hex()
}

/// Return the lowercase hexadecimal SHA-256 digest of UTF-8 `text`.
pub fn sha256_text(text: &str) -> String {
    sha256_bytes(text.as_bytes())
}

/// Stream-hash a file on disk and return its lowercase hex SHA-256 digest.
pub fn sha256_file(path: impl AsRef<Path>) -> Result<String> {
    let mut file = File::open(path)?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 65536];
    loop {
        let n = file.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hasher.finalize_hex())
}

fn is_canonical_sha256(name: &str) -> bool {
    name.len() == 64 && name.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

fn validate_sha256(digest: &str) -> Result<String> {
    let cleaned = digest.trim().to_ascii_lowercase();
    if !is_canonical_sha256(&cleaned) {
        return Err(NormaError::InvalidInput(format!(
            "invalid sha256 digest: {digest:?}"
        )));
    }
    Ok(cleaned)
}

fn fsync_dir(dir: &Path) {
    if let Ok(file) = File::open(dir) {
        let _ = file.sync_all();
    }
}

fn create_unique_staging(parent: &Path) -> Result<(PathBuf, File)> {
    const MAX_ATTEMPTS: usize = 64;
    let pid = std::process::id();
    for attempt in 0..MAX_ATTEMPTS {
        let seq = BLOB_TMP_SEQ.fetch_add(1, Ordering::Relaxed);
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let mut hasher = RandomState::new().build_hasher();
        hasher.write_u32(pid);
        hasher.write_u64(seq);
        hasher.write_u128(nanos);
        hasher.write_usize(attempt);
        let entropy = hasher.finish();
        let staging = parent.join(format!(".blob-{pid}-{seq}-{entropy:016x}"));
        match OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&staging)
        {
            Ok(file) => return Ok((staging, file)),
            Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(err) => return Err(NormaError::Io(err)),
        }
    }
    Err(NormaError::Io(std::io::Error::new(
        std::io::ErrorKind::AlreadyExists,
        "failed to create unique staging file after 64 attempts",
    )))
}

/// Metadata describing an immutable content-addressed object.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BlobMeta {
    /// Lowercase hexadecimal SHA-256 digest.
    pub sha256: String,
    /// Payload size in bytes.
    pub size_bytes: usize,
    /// Declared media type.
    pub media_type: String,
    /// On-disk filesystem path.
    pub path: PathBuf,
    /// True if this call created a new blob; false on idempotent dedup.
    pub created: bool,
}

/// Local filesystem content-addressed blob store (`objects/<sha[:2]>/<sha>`).
#[derive(Debug, Clone)]
pub struct ContentAddressedBlobStore {
    root: PathBuf,
    objects_dir: PathBuf,
    fsync: bool,
}

impl ContentAddressedBlobStore {
    /// Initialize a CAS rooted at `root`.
    pub fn new(root: impl AsRef<Path>, fsync: bool) -> Result<Self> {
        let root_path = root.as_ref().to_path_buf();
        let objects_dir = root_path.join("objects");
        fs::create_dir_all(&objects_dir)?;
        Ok(Self {
            root: root_path,
            objects_dir,
            fsync,
        })
    }

    /// Return the store root directory.
    pub fn root(&self) -> &Path {
        &self.root
    }

    /// Return the resolved path for a validated SHA-256 digest.
    pub fn path_for(&self, digest: &str) -> Result<PathBuf> {
        let sha = validate_sha256(digest)?;
        Ok(self.objects_dir.join(&sha[..2]).join(&sha))
    }

    /// Return true if a regular object file with `digest` is currently stored.
    pub fn exists(&self, digest: &str) -> Result<bool> {
        let path = self.path_for(digest)?;
        match fs::symlink_metadata(&path) {
            Ok(meta) => Ok(meta.file_type().is_file()),
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(false),
            Err(err) => Err(NormaError::Io(err)),
        }
    }

    /// Store `data` immutably by SHA-256.
    ///
    /// Verifies existing regular objects on the fast path, atomically heals corrupted
    /// regular files, and fails closed on non-regular obstructions.
    pub fn put(&self, data: &[u8], media_type: &str) -> Result<BlobMeta> {
        let media = if media_type.is_empty() {
            "application/octet-stream"
        } else {
            media_type
        };
        let digest = sha256_bytes(data);
        let dest = self.path_for(&digest)?;
        match fs::symlink_metadata(&dest) {
            Ok(meta) => {
                if !meta.file_type().is_file() {
                    return Err(NormaError::BlobCorruption(format!(
                        "blob destination '{digest}' is obstructed by a non-regular entry"
                    )));
                }
                match sha256_file(&dest) {
                    Ok(actual) if actual == digest => {
                        return Ok(BlobMeta {
                            sha256: digest,
                            size_bytes: data.len(),
                            media_type: media.to_string(),
                            path: dest,
                            created: false,
                        });
                    }
                    Ok(_) => {}
                    Err(NormaError::Io(err)) if err.kind() == std::io::ErrorKind::NotFound => {}
                    Err(err) => return Err(err),
                }
            }
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => {}
            Err(err) => return Err(NormaError::Io(err)),
        }

        let parent = dest.parent().unwrap_or(&self.objects_dir);
        fs::create_dir_all(parent)?;
        let (staging, mut file) = create_unique_staging(parent)?;
        let write_res = (|| -> std::io::Result<()> {
            file.write_all(data)?;
            file.flush()?;
            if self.fsync {
                file.sync_all()?;
            }
            Ok(())
        })();
        drop(file);
        if let Err(err) = write_res {
            let _ = fs::remove_file(&staging);
            return Err(NormaError::Io(err));
        }

        let mut staging_moved = false;
        let created = match fs::hard_link(&staging, &dest) {
            Ok(()) => {
                if self.fsync {
                    fsync_dir(parent);
                }
                true
            }
            Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => {
                let dest_meta = match fs::symlink_metadata(&dest) {
                    Ok(meta) => meta,
                    Err(meta_err) => {
                        let _ = fs::remove_file(&staging);
                        return Err(NormaError::Io(meta_err));
                    }
                };
                if !dest_meta.file_type().is_file() {
                    let _ = fs::remove_file(&staging);
                    return Err(NormaError::BlobCorruption(format!(
                        "blob destination '{digest}' is obstructed by a non-regular entry"
                    )));
                }
                let actual = match sha256_file(&dest) {
                    Ok(h) => h,
                    Err(hash_err) => {
                        let _ = fs::remove_file(&staging);
                        return Err(hash_err);
                    }
                };
                if actual == digest {
                    false
                } else {
                    if let Err(rename_err) = fs::rename(&staging, &dest) {
                        let _ = fs::remove_file(&staging);
                        return Err(NormaError::Io(rename_err));
                    }
                    staging_moved = true;
                    if self.fsync {
                        fsync_dir(parent);
                    }
                    true
                }
            }
            Err(err) => {
                let _ = fs::remove_file(&staging);
                return Err(NormaError::Io(err));
            }
        };
        if !staging_moved {
            let _ = fs::remove_file(&staging);
        }

        Ok(BlobMeta {
            sha256: digest,
            size_bytes: data.len(),
            media_type: media.to_string(),
            path: dest,
            created,
        })
    }

    /// Read bytes for `digest`, failing closed with [`NormaError::BlobCorruption`] when `verify` is true.
    pub fn get(&self, digest: &str, verify: bool) -> Result<Vec<u8>> {
        let sha = validate_sha256(digest)?;
        let target = self.path_for(&sha)?;
        let meta = fs::symlink_metadata(&target)?;
        if !meta.file_type().is_file() {
            return Err(NormaError::BlobCorruption(format!(
                "blob '{sha}' is not a regular file"
            )));
        }
        let data = fs::read(&target)?;
        if verify {
            let actual = sha256_bytes(&data);
            if actual != sha {
                return Err(NormaError::BlobCorruption(format!(
                    "blob '{sha}' failed integrity check (actual sha256={actual})"
                )));
            }
        }
        Ok(data)
    }

    /// List all stored SHA-256 digests in deterministic sorted order.
    pub fn list_hashes(&self) -> Result<Vec<String>> {
        let mut digests = Vec::new();
        if !self.objects_dir.is_dir() {
            return Ok(digests);
        }
        for shard in fs::read_dir(&self.objects_dir)? {
            let shard_entry = shard?;
            if !shard_entry.file_type()?.is_dir() {
                continue;
            }
            let shard_path = shard_entry.path();
            let Some(shard_name) = shard_path.file_name().and_then(|n| n.to_str()) else {
                continue;
            };
            if shard_name.len() != 2 {
                continue;
            }
            for entry in fs::read_dir(&shard_path)? {
                let entry = entry?;
                let Ok(ft) = entry.file_type() else {
                    continue;
                };
                if !ft.is_file() {
                    continue;
                }
                let path = entry.path();
                if let Some(name) = path.file_name().and_then(|n| n.to_str()) {
                    if is_canonical_sha256(name) && name.starts_with(shard_name) {
                        digests.push(name.to_string());
                    }
                }
            }
        }
        digests.sort();
        Ok(digests)
    }

    /// Verify every stored blob on disk and return a sorted list of corrupted digests.
    pub fn verify_all(&self) -> Result<Vec<String>> {
        let mut corrupted = Vec::new();
        for digest in self.list_hashes()? {
            let actual = sha256_file(self.path_for(&digest)?)?;
            if actual != digest {
                corrupted.push(digest);
            }
        }
        Ok(corrupted)
    }
}

/// Versioned provenance-bearing data envelope with SHA-256 payload integrity
/// matching `contracts/envelope-v1.schema.json`.
#[derive(Debug, Clone, PartialEq)]
pub struct Envelope {
    /// Contract schema version (`1`).
    pub schema_version: i64,
    /// Logical envelope kind.
    pub kind: String,
    /// Producer identifier.
    pub producer: String,
    /// RFC 3339 creation timestamp.
    pub created_at: String,
    /// Provenance metadata object.
    pub provenance: BTreeMap<String, JsonValue>,
    /// Lowercase SHA-256 hex digest of canonical JSON `payload`.
    pub payload_sha256: String,
    /// Arbitrary JSON payload.
    pub payload: JsonValue,
}

impl Envelope {
    /// Create a verified [`Envelope`], computing `payload_sha256` from canonical JSON.
    pub fn new(
        kind: impl Into<String>,
        payload: JsonValue,
        producer: impl Into<String>,
        provenance: BTreeMap<String, JsonValue>,
        created_at: impl Into<String>,
    ) -> Result<Self> {
        let producer_str = producer.into();
        let canonical = payload
            .try_to_json_string()
            .map_err(|err| NormaError::Envelope(format!("invalid envelope payload: {err}")))?;
        let digest = sha256_text(&canonical);
        let env = Self {
            schema_version: ENVELOPE_SCHEMA_VERSION,
            kind: kind.into(),
            producer: if producer_str.is_empty() {
                "norma".to_string()
            } else {
                producer_str
            },
            created_at: created_at.into(),
            provenance,
            payload_sha256: digest,
            payload,
        };
        env.validate()?;
        Ok(env)
    }

    /// Verify schema version, required fields, and payload SHA-256 integrity (fail-closed).
    pub fn validate(&self) -> Result<()> {
        if self.schema_version != ENVELOPE_SCHEMA_VERSION {
            return Err(NormaError::Envelope(format!(
                "unsupported envelope schema_version: {} (expected {ENVELOPE_SCHEMA_VERSION})",
                self.schema_version
            )));
        }
        if self.kind.trim().is_empty() {
            return Err(NormaError::Envelope(
                "envelope kind must be non-empty".to_string(),
            ));
        }
        if self.producer.trim().is_empty() {
            return Err(NormaError::Envelope(
                "envelope producer must be non-empty".to_string(),
            ));
        }
        if !is_valid_rfc3339(&self.created_at) {
            return Err(NormaError::Envelope(
                "envelope created_at must be a valid RFC 3339 date-time".to_string(),
            ));
        }
        JsonValue::Object(self.provenance.clone())
            .try_to_json_string()
            .map_err(|err| NormaError::Envelope(format!("invalid envelope provenance: {err}")))?;
        if !is_canonical_sha256(&self.payload_sha256) {
            return Err(NormaError::Envelope(
                "envelope payload_sha256 must be a lowercase 64-hex SHA-256 digest".to_string(),
            ));
        }
        let canonical = self
            .payload
            .try_to_json_string()
            .map_err(|err| NormaError::Envelope(format!("invalid envelope payload: {err}")))?;
        let actual = sha256_text(&canonical);
        if self.payload_sha256 != actual {
            return Err(NormaError::Envelope(format!(
                "envelope payload_sha256 mismatch: declared={}, actual={actual}",
                self.payload_sha256
            )));
        }
        Ok(())
    }

    /// Parse and fail-closed verify an [`Envelope`] from a [`JsonValue`].
    pub fn from_json(value: &JsonValue) -> Result<Self> {
        let obj = value.as_object().ok_or_else(|| {
            NormaError::Envelope("envelope root must be a JSON object".to_string())
        })?;
        let allowed = [
            "schema_version",
            "kind",
            "producer",
            "created_at",
            "provenance",
            "payload_sha256",
            "payload",
        ];
        for key in obj.keys() {
            if !allowed.contains(&key.as_str()) {
                return Err(NormaError::Envelope(format!(
                    "unknown envelope field '{key}'"
                )));
            }
        }
        let schema_version = obj
            .get("schema_version")
            .and_then(JsonValue::as_i64)
            .ok_or_else(|| NormaError::Envelope("missing integer 'schema_version'".to_string()))?;
        let kind = obj
            .get("kind")
            .and_then(JsonValue::as_str)
            .ok_or_else(|| NormaError::Envelope("missing string 'kind'".to_string()))?
            .to_string();
        let producer = obj
            .get("producer")
            .and_then(JsonValue::as_str)
            .ok_or_else(|| NormaError::Envelope("missing string 'producer'".to_string()))?
            .to_string();
        let created_at = obj
            .get("created_at")
            .and_then(JsonValue::as_str)
            .ok_or_else(|| NormaError::Envelope("missing string 'created_at'".to_string()))?
            .to_string();
        let provenance = match obj.get("provenance") {
            Some(JsonValue::Object(map)) => map.clone(),
            _ => {
                return Err(NormaError::Envelope(
                    "missing object 'provenance'".to_string(),
                ))
            }
        };
        let payload_sha256 = obj
            .get("payload_sha256")
            .and_then(JsonValue::as_str)
            .ok_or_else(|| NormaError::Envelope("missing string 'payload_sha256'".to_string()))?
            .to_string();
        let payload = obj
            .get("payload")
            .ok_or_else(|| NormaError::Envelope("missing 'payload'".to_string()))?
            .clone();

        let env = Self {
            schema_version,
            kind,
            producer,
            created_at,
            provenance,
            payload_sha256,
            payload,
        };
        env.validate()?;
        Ok(env)
    }

    /// Convert to a contract-compliant [`JsonValue`].
    pub fn to_json(&self) -> JsonValue {
        let mut map = BTreeMap::new();
        map.insert("schema_version".into(), JsonValue::Int(self.schema_version));
        map.insert("kind".into(), JsonValue::String(self.kind.clone()));
        map.insert("producer".into(), JsonValue::String(self.producer.clone()));
        map.insert(
            "created_at".into(),
            JsonValue::String(self.created_at.clone()),
        );
        map.insert(
            "provenance".into(),
            JsonValue::Object(self.provenance.clone()),
        );
        map.insert(
            "payload_sha256".into(),
            JsonValue::String(self.payload_sha256.clone()),
        );
        map.insert("payload".into(), self.payload.clone());
        JsonValue::Object(map)
    }

    /// Atomically persist this envelope as UTF-8 JSON.
    pub fn dump(&self, path: impl AsRef<Path>, fsync: bool) -> Result<PathBuf> {
        self.validate()?;
        let body = self
            .to_json()
            .try_to_json_string()
            .map_err(|err| NormaError::Envelope(format!("failed to serialize envelope: {err}")))?;
        let encoded = format!("{body}\n");
        atomic_write_text(path, &encoded, fsync)
    }

    /// Load and fail-closed verify an envelope from disk.
    pub fn load(path: impl AsRef<Path>) -> Result<Self> {
        let raw = fs::read_to_string(path)?;
        let parsed = JsonValue::parse(&raw)
            .map_err(|err| NormaError::Envelope(format!("invalid envelope JSON: {err}")))?;
        Self::from_json(&parsed)
    }
}

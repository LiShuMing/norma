package blobs

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func TestCASPutGetIdempotencyAndCorruption(t *testing.T) {
	store, err := NewContentAddressedBlobStore(t.TempDir(), true)
	if err != nil {
		t.Fatalf("new store: %v", err)
	}
	payload := []byte("immutable norma blob")
	meta1, err := store.Put(payload, "text/plain")
	if err != nil {
		t.Fatalf("first put: %v", err)
	}
	if !meta1.Created {
		t.Fatal("expected first put to create blob")
	}
	meta2, err := store.Put(payload, "text/plain")
	if err != nil {
		t.Fatalf("second put: %v", err)
	}
	if meta2.Created {
		t.Fatal("expected duplicate put to be idempotent no-op")
	}

	got, err := store.Get(meta1.SHA256, true)
	if err != nil || string(got) != string(payload) {
		t.Fatalf("get mismatch: err=%v got=%q", err, string(got))
	}

	corrupted, err := store.VerifyAll()
	if err != nil || len(corrupted) != 0 {
		t.Fatalf("expected clean VerifyAll, got err=%v corrupted=%v", err, corrupted)
	}

	// Tamper with stored blob and assert fail-closed corruption detection.
	if err := os.WriteFile(meta1.Path, []byte("tampered!"), 0o644); err != nil {
		t.Fatalf("tamper write: %v", err)
	}
	if _, err := store.Get(meta1.SHA256, true); !errors.Is(err, ErrBlobCorruption) {
		t.Fatalf("expected ErrBlobCorruption, got %v", err)
	}
	corrupted, err = store.VerifyAll()
	if err != nil || len(corrupted) != 1 || corrupted[0] != meta1.SHA256 {
		t.Fatalf("expected VerifyAll to report tampered blob, got %v (err=%v)", corrupted, err)
	}
}

func TestEnvelopeGoldenFixturesAndRoundTrip(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "contracts", "fixtures", "envelope-v1.json"))
	if err != nil {
		t.Fatalf("read envelope fixture: %v", err)
	}
	var fixture struct {
		Valid []struct {
			Name   string          `json:"name"`
			Record json.RawMessage `json:"record"`
		} `json:"valid"`
		Invalid []struct {
			Name   string          `json:"name"`
			Record json.RawMessage `json:"record"`
		} `json:"invalid"`
	}
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatalf("unmarshal fixture: %v", err)
	}

	for _, tc := range fixture.Valid {
		t.Run("valid/"+tc.Name, func(t *testing.T) {
			env, err := DecodeEnvelope(tc.Record)
			if err != nil {
				t.Fatalf("expected valid envelope, got %v", err)
			}
			dest := filepath.Join(t.TempDir(), "env.json")
			if err := env.Dump(dest, true); err != nil {
				t.Fatalf("dump envelope: %v", err)
			}
			loaded, err := Load(dest)
			if err != nil {
				t.Fatalf("load envelope: %v", err)
			}
			if loaded.PayloadSHA256 != env.PayloadSHA256 {
				t.Fatalf("digest mismatch: %s vs %s", loaded.PayloadSHA256, env.PayloadSHA256)
			}
		})
	}
	for _, tc := range fixture.Invalid {
		t.Run("invalid/"+tc.Name, func(t *testing.T) {
			if _, err := DecodeEnvelope(tc.Record); !errors.Is(err, ErrEnvelope) {
				t.Fatalf("expected ErrEnvelope, got %v", err)
			}
		})
	}

	// Verify NewEnvelope creates a valid self-consistent envelope.
	fresh, err := NewEnvelope("test.kind", map[string]any{"b": 2, "a": 1}, "go-test", nil)
	if err != nil {
		t.Fatalf("NewEnvelope failed: %v", err)
	}
	if err := fresh.Validate(); err != nil {
		t.Fatalf("fresh envelope invalid: %v", err)
	}
}

func TestBlobStoreIntegrityHealingObstructionsAndListHashes(t *testing.T) {
	// Bug 9: corrupted regular blob is healed on re-put; dir & dangling symlink fail closed.
	store, err := NewContentAddressedBlobStore(t.TempDir(), true)
	if err != nil {
		t.Fatalf("new store: %v", err)
	}
	payload := []byte("immutable norma evidence payload")
	meta1, err := store.Put(payload, "application/octet-stream")
	if err != nil || !meta1.Created {
		t.Fatalf("initial put failed: meta=%+v err=%v", meta1, err)
	}
	if err := os.WriteFile(meta1.Path, []byte("CORRUPTED"), 0o644); err != nil {
		t.Fatalf("corrupt write: %v", err)
	}
	healed, err := store.Put(payload, "application/octet-stream")
	if err != nil || !healed.Created {
		t.Fatalf("expected Put to heal corrupted blob, got meta=%+v err=%v", healed, err)
	}
	got, err := store.Get(meta1.SHA256, true)
	if err != nil || string(got) != string(payload) {
		t.Fatalf("expected healed payload, got %q err=%v", string(got), err)
	}
	corrupted, err := store.VerifyAll()
	if err != nil || len(corrupted) != 0 {
		t.Fatalf("expected clean VerifyAll after heal, got %v err=%v", corrupted, err)
	}

	// Directory obstruction at destination path fails closed.
	dirPayload := []byte("dir obstructed")
	dirDigest := SHA256Bytes(dirPayload)
	dirStore, err := NewContentAddressedBlobStore(t.TempDir(), false)
	if err != nil {
		t.Fatalf("new dir store: %v", err)
	}
	dirDest, err := dirStore.PathFor(dirDigest)
	if err != nil {
		t.Fatalf("path for: %v", err)
	}
	if err := os.MkdirAll(dirDest, 0o755); err != nil {
		t.Fatalf("mkdir obstruction: %v", err)
	}
	if _, err := dirStore.Put(dirPayload, ""); !errors.Is(err, ErrBlobCorruption) {
		t.Fatalf("expected ErrBlobCorruption on dir obstruction, got %v", err)
	}
	if ok, err := dirStore.Exists(dirDigest); err != nil || ok {
		t.Fatalf("expected Exists=false for dir obstruction, got ok=%v err=%v", ok, err)
	}

	// Dangling symlink obstruction fails closed and does not break ListHashes/VerifyAll.
	symStore, err := NewContentAddressedBlobStore(t.TempDir(), false)
	if err != nil {
		t.Fatalf("new sym store: %v", err)
	}
	symDest, err := symStore.PathFor(dirDigest)
	if err != nil {
		t.Fatalf("path for: %v", err)
	}
	if err := os.MkdirAll(filepath.Dir(symDest), 0o755); err != nil {
		t.Fatalf("mkdir shard: %v", err)
	}
	if err := os.Symlink("/nonexistent/target", symDest); err != nil {
		t.Fatalf("symlink: %v", err)
	}
	if _, err := symStore.Put(dirPayload, ""); !errors.Is(err, ErrBlobCorruption) {
		t.Fatalf("expected ErrBlobCorruption on symlink obstruction, got %v", err)
	}
	if hashes, err := symStore.ListHashes(); err != nil || len(hashes) != 0 {
		t.Fatalf("expected empty ListHashes on dangling symlink, got %v err=%v", hashes, err)
	}

	// Bug 39: misplaced shard entry is ignored by ListHashes and does not crash VerifyAll.
	objectsDir := filepath.Join(store.Root(), "objects")
	if err := os.MkdirAll(filepath.Join(objectsDir, "aa"), 0o755); err != nil {
		t.Fatalf("mkdir aa: %v", err)
	}
	misplaced := filepath.Join(objectsDir, "aa", "bb00000000000000000000000000000000000000000000000000000000000000")
	if err := os.WriteFile(misplaced, []byte("stray"), 0o644); err != nil {
		t.Fatalf("write misplaced: %v", err)
	}
	hashes, err := store.ListHashes()
	if err != nil || len(hashes) != 1 || hashes[0] != meta1.SHA256 {
		t.Fatalf("expected only healthy digest, got %v err=%v", hashes, err)
	}
	if corrupted, err := store.VerifyAll(); err != nil || len(corrupted) != 0 {
		t.Fatalf("expected clean VerifyAll with misplaced file, got %v err=%v", corrupted, err)
	}
}

func TestEnvelopeStructInt64WholeFloatAndStrictDecodeParity(t *testing.T) {
	// Bug 26 Case 1: Go struct with non-alphabetical field tags round-trips cleanly.
	type sampleStruct struct {
		SchemaVersion int    `json:"schema_version"`
		RecordID      string `json:"record_id"`
		Alpha         string `json:"alpha"`
	}
	env, err := NewEnvelope("sample.struct", sampleStruct{
		SchemaVersion: 1,
		RecordID:      "rec-1",
		Alpha:         "ok",
	}, "go-svc", map[string]any{"source": "go"})
	if err != nil {
		t.Fatalf("NewEnvelope(struct) failed: %v", err)
	}
	dest := filepath.Join(t.TempDir(), "struct_env.json")
	if err := env.Dump(dest, false); err != nil {
		t.Fatalf("Dump(struct) failed: %v", err)
	}
	loaded, err := Load(dest)
	if err != nil {
		t.Fatalf("Load(struct) failed: %v", err)
	}
	if loaded.PayloadSHA256 != env.PayloadSHA256 {
		t.Fatalf("sha mismatch: %s vs %s", loaded.PayloadSHA256, env.PayloadSHA256)
	}

	// Bug 26 Case 2a & 3: int64 > 2^53 and whole float 1.0 verify losslessly.
	int64JSON := []byte(`{"schema_version":1,"kind":"ids","producer":"py","created_at":"2026-01-15T12:00:00.000Z","provenance":{},"payload_sha256":"` +
		SHA256Text(`{"id":9007199254740993}`) + `","payload":{"id":9007199254740993}}`)
	if _, err := DecodeEnvelope(int64JSON); err != nil {
		t.Fatalf("expected int64 > 2^53 envelope to verify, got %v", err)
	}

	wholeFloatJSON := []byte(`{"schema_version":1,"kind":"eval","producer":"py","created_at":"2026-01-15T12:00:00.000Z","provenance":{},"payload_sha256":"` +
		SHA256Text(`{"hit_rate_at_k":1}`) + `","payload":{"hit_rate_at_k":1.0}}`)
	if _, err := DecodeEnvelope(wholeFloatJSON); err != nil {
		t.Fatalf("expected whole float 1.0 envelope to verify, got %v", err)
	}

	// Bug 26 Case 2b/2c/2d: reject null provenance, missing payload, uppercase keys, bad date-time.
	invalidCases := map[string]string{
		"null_provenance": `{"schema_version":1,"kind":"k","producer":"p","created_at":"2026-01-15T12:00:00Z","provenance":null,"payload_sha256":"` + SHA256Text(`{}`) + `","payload":{}}`,
		"missing_payload": `{"schema_version":1,"kind":"k","producer":"p","created_at":"2026-01-15T12:00:00Z","provenance":{},"payload_sha256":"` + SHA256Text(`null`) + `"}`,
		"uppercase_keys":  `{"SCHEMA_VERSION":1,"KIND":"k","PRODUCER":"p","CREATED_AT":"2026-01-15T12:00:00Z","PROVENANCE":{},"PAYLOAD_SHA256":"` + SHA256Text(`{}`) + `","PAYLOAD":{}}`,
		"invalid_date":    `{"schema_version":1,"kind":"k","producer":"p","created_at":"not-a-date","provenance":{},"payload_sha256":"` + SHA256Text(`{}`) + `","payload":{}}`,
	}
	for name, raw := range invalidCases {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeEnvelope([]byte(raw)); !errors.Is(err, ErrEnvelope) {
				t.Fatalf("expected ErrEnvelope for %s, got %v", name, err)
			}
		})
	}
}

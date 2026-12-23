//! Deterministic URL canonicalization aligned with Norma Python and Go.

use std::collections::HashSet;

use crate::error::{NormaError, Result};

/// Default tracking query parameters removed during canonicalization.
pub const DEFAULT_TRACKING_PARAMS: &[&str] = &[
    "fbclid", "gclid", "igshid", "mc_cid", "mc_eid", "ref", "ref_src", "spm",
];

/// Configuration options for [`canonicalize_url`].
#[derive(Debug, Clone)]
pub struct CanonicalizeOptions {
    /// Remove URL fragments (`#...`). Default: `true`.
    pub strip_fragments: bool,
    /// Remove `utm_*` and [`DEFAULT_TRACKING_PARAMS`]. Default: `true`.
    pub strip_tracking_params: bool,
    /// Additional case-insensitive query parameter names to remove.
    pub extra_drop_params: Vec<String>,
    /// Strip a leading `www.` label from the hostname. Default: `false`.
    pub strip_www: bool,
    /// Preserve trailing slashes on non-root paths. Default: `false`.
    pub preserve_trailing_slash: bool,
}

impl Default for CanonicalizeOptions {
    fn default() -> Self {
        Self {
            strip_fragments: true,
            strip_tracking_params: true,
            extra_drop_params: Vec::new(),
            strip_www: false,
            preserve_trailing_slash: false,
        }
    }
}

/// Normalize an HTTP(S) URL for deduplication, provenance, and cache keys.
pub fn canonicalize_url(raw_url: &str, opts: &CanonicalizeOptions) -> Result<String> {
    let cleaned = raw_url.trim();
    if cleaned.is_empty() {
        return Err(NormaError::InvalidInput(
            "URL must be non-empty".to_string(),
        ));
    }
    let Some((scheme_raw, after_scheme)) = cleaned.split_once("://") else {
        return Err(NormaError::InvalidInput(format!(
            "invalid URL: {raw_url:?}"
        )));
    };
    let scheme = scheme_raw.to_ascii_lowercase();
    if scheme.is_empty() {
        return Err(NormaError::InvalidInput(format!(
            "invalid URL: {raw_url:?}"
        )));
    }

    let (without_frag, fragment) = match after_scheme.split_once('#') {
        Some((before, frag)) => (before, Some(frag)),
        None => (after_scheme, None),
    };
    let (before_query, raw_query) = match without_frag.split_once('?') {
        Some((before, q)) => (before, Some(q)),
        None => (without_frag, None),
    };
    let (authority, raw_path) = match before_query.split_once('/') {
        Some((auth, path_tail)) => (auth, format!("/{path_tail}")),
        None => (before_query, "/".to_string()),
    };

    let (userinfo, hostport) = match authority.rsplit_once('@') {
        Some((u, hp)) => (Some(u), hp),
        None => (None, authority),
    };
    let (host_raw, port) = split_host_port(hostport)?;
    let mut host = host_raw.to_ascii_lowercase();
    while host.ends_with('.') {
        host.pop();
    }
    if host.is_empty() {
        return Err(NormaError::InvalidInput(format!(
            "invalid URL: {raw_url:?}"
        )));
    }
    if opts.strip_www && host.starts_with("www.") && host.len() > 4 {
        host = host[4..].to_string();
    }
    let host_formatted = if host.contains(':') {
        format!("[{host}]")
    } else {
        host
    };
    let default_port =
        (scheme == "http" && port == Some(80)) || (scheme == "https" && port == Some(443));
    let mut netloc = match port {
        Some(p) if !default_port => format!("{host_formatted}:{p}"),
        _ => host_formatted,
    };
    if let Some(u) = userinfo {
        if !u.is_empty() {
            netloc = format!("{u}@{netloc}");
        }
    }

    let mut path = raw_path;
    if path.len() > 1 && !opts.preserve_trailing_slash {
        let trimmed = path.trim_end_matches('/');
        path = if trimmed.is_empty() {
            "/".to_string()
        } else {
            trimmed.to_string()
        };
    }

    let mut drop_exact: HashSet<String> = opts
        .extra_drop_params
        .iter()
        .map(|p| p.to_ascii_lowercase())
        .collect();
    if opts.strip_tracking_params {
        for &p in DEFAULT_TRACKING_PARAMS {
            drop_exact.insert(p.to_string());
        }
    }

    let mut kept: Vec<(String, String)> = Vec::new();
    if let Some(q) = raw_query {
        for pair in q.split('&') {
            if pair.is_empty() {
                continue;
            }
            let (k_raw, v_raw) = pair.split_once('=').unwrap_or((pair, ""));
            let k = percent_decode(k_raw);
            let v = percent_decode(v_raw);
            let low = k.to_ascii_lowercase();
            if opts.strip_tracking_params && low.starts_with("utm_") {
                continue;
            }
            if drop_exact.contains(&low) {
                continue;
            }
            kept.push((k, v));
        }
    }
    kept.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| a.1.cmp(&b.1)));

    let mut out = format!("{scheme}://{netloc}{path}");
    if !kept.is_empty() {
        out.push('?');
        for (idx, (k, v)) in kept.iter().enumerate() {
            if idx > 0 {
                out.push('&');
            }
            out.push_str(&percent_encode_query(k));
            out.push('=');
            out.push_str(&percent_encode_query(v));
        }
    }
    if !opts.strip_fragments {
        if let Some(frag) = fragment {
            if !frag.is_empty() {
                out.push('#');
                out.push_str(frag);
            }
        }
    }
    Ok(out)
}

fn parse_optional_port(port: &str) -> Result<Option<u16>> {
    if port.is_empty() {
        return Ok(None);
    }
    if !port.bytes().all(|b| b.is_ascii_digit()) {
        return Err(NormaError::InvalidInput(format!("invalid port: {port:?}")));
    }
    let parsed = port
        .parse::<u16>()
        .map_err(|_| NormaError::InvalidInput(format!("port out of range 0-65535: {port:?}")))?;
    Ok(Some(parsed))
}

fn split_host_port(hostport: &str) -> Result<(&str, Option<u16>)> {
    if let Some(rest) = hostport.strip_prefix('[') {
        let Some(end) = rest.find(']') else {
            return Err(NormaError::InvalidInput(
                "unterminated IPv6 host literal".to_string(),
            ));
        };
        let host = &rest[..end];
        let after = &rest[end + 1..];
        if after.is_empty() {
            return Ok((host, None));
        }
        let Some(port_str) = after.strip_prefix(':') else {
            return Err(NormaError::InvalidInput(format!(
                "invalid trailing authority after IPv6 literal: {after:?}"
            )));
        };
        let port = parse_optional_port(port_str)?;
        return Ok((host, port));
    }
    if hostport.contains('[') || hostport.contains(']') {
        return Err(NormaError::InvalidInput(format!(
            "invalid brackets in host: {hostport:?}"
        )));
    }
    if let Some((host, port_str)) = hostport.rsplit_once(':') {
        if host.contains(':') {
            return Err(NormaError::InvalidInput(format!(
                "unbracketed IPv6 host literal: {hostport:?}"
            )));
        }
        let port = parse_optional_port(port_str)?;
        return Ok((host, port));
    }
    Ok((hostport, None))
}

fn hex_val(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

fn percent_decode(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'+' {
            out.push(b' ');
            i += 1;
        } else if bytes[i] == b'%' && i + 2 < bytes.len() {
            if let (Some(hi), Some(lo)) = (hex_val(bytes[i + 1]), hex_val(bytes[i + 2])) {
                out.push((hi << 4) | lo);
                i += 3;
                continue;
            }
            out.push(bytes[i]);
            i += 1;
        } else {
            out.push(bytes[i]);
            i += 1;
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn percent_encode_query(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(b as char);
            }
            b' ' => out.push('+'),
            other => {
                out.push('%');
                let hi = (other >> 4) & 0x0f;
                let lo = other & 0x0f;
                out.push(
                    char::from_digit(u32::from(hi), 16)
                        .unwrap_or('0')
                        .to_ascii_uppercase(),
                );
                out.push(
                    char::from_digit(u32::from(lo), 16)
                        .unwrap_or('0')
                        .to_ascii_uppercase(),
                );
            }
        }
    }
    out
}

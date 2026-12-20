//! Secret redaction utilities and SSRF URL validation guardrails.

use std::collections::{BTreeMap, HashSet};
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr};

use crate::error::{NormaError, Result};

const REDACTED: &str = "[REDACTED]";

/// Default case-insensitive field names whose values are unconditionally redacted.
pub const DEFAULT_SENSITIVE_KEYS: &[&str] = &[
    "api_key",
    "apikey",
    "authorization",
    "access_token",
    "refresh_token",
    "secret",
    "secret_key",
    "password",
    "passwd",
    "private_key",
    "cookie",
    "set-cookie",
    "x-api-key",
];

const BLOCKED_HOSTS: &[&str] = &[
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
];

/// Zero-dependency secret redactor covering PEM keys, auth headers, URL userinfo,
/// common API/cloud tokens, and key-value assignments.
#[derive(Debug, Clone)]
pub struct Redactor {
    sensitive_keys: HashSet<String>,
}

impl Default for Redactor {
    fn default() -> Self {
        Self::new()
    }
}

impl Redactor {
    /// Create a [`Redactor`] initialized with [`DEFAULT_SENSITIVE_KEYS`].
    pub fn new() -> Self {
        let sensitive_keys = DEFAULT_SENSITIVE_KEYS
            .iter()
            .map(|k| (*k).to_ascii_lowercase())
            .collect();
        Self { sensitive_keys }
    }

    /// Return true when `key` is treated as sensitive (case-insensitive).
    pub fn is_sensitive_key(&self, key: &str) -> bool {
        self.sensitive_keys.contains(&key.to_ascii_lowercase())
    }

    /// Return a copy of `text` with `extra_secrets` and built-in secret patterns redacted.
    pub fn redact_text(&self, text: &str, extra_secrets: &[&str]) -> String {
        let mut out = text.to_string();
        for &secret in extra_secrets {
            if !secret.is_empty() {
                out = out.replace(secret, REDACTED);
            }
        }
        out = redact_pem_blocks(&out);
        out = redact_auth_scheme(&out, "Bearer");
        out = redact_auth_scheme(&out, "Basic");
        out = redact_url_userinfo(&out);
        out = redact_prefixed_tokens(&out);
        out = redact_kv_secrets(&out);
        out
    }

    /// Return a redacted copy of a string key-value map.
    pub fn redact_string_map(&self, data: &BTreeMap<String, String>) -> BTreeMap<String, String> {
        data.iter()
            .map(|(k, v)| {
                let value = if self.is_sensitive_key(k) {
                    REDACTED.to_string()
                } else {
                    self.redact_text(v, &[])
                };
                (k.clone(), value)
            })
            .collect()
    }
}

fn redact_pem_blocks(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    let mut rest = input;
    while let Some(start) = rest.find("-----BEGIN ") {
        out.push_str(&rest[..start]);
        let after_begin = &rest[start..];
        if let Some(header_end) = after_begin.find("PRIVATE KEY-----") {
            let after_header = &after_begin[header_end + "PRIVATE KEY-----".len()..];
            if let Some(end_marker) = after_header.find("-----END ") {
                let tail = &after_header[end_marker..];
                if let Some(footer_end) = tail.find("PRIVATE KEY-----") {
                    out.push_str("[REDACTED:PRIVATE_KEY]");
                    rest = &tail[footer_end + "PRIVATE KEY-----".len()..];
                    continue;
                }
            }
        }
        out.push_str("-----BEGIN ");
        rest = &after_begin["-----BEGIN ".len()..];
    }
    out.push_str(rest);
    out
}

fn is_token_char(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'~' | b'+' | b'/' | b'=' | b'-')
}

fn redact_auth_scheme(input: &str, scheme: &str) -> String {
    let bytes = input.as_bytes();
    let scheme_len = scheme.len();
    let mut out = String::with_capacity(input.len());
    let mut i = 0;
    while i < bytes.len() {
        if i + scheme_len < bytes.len()
            && input[i..i + scheme_len].eq_ignore_ascii_case(scheme)
            && bytes[i + scheme_len].is_ascii_whitespace()
        {
            let mut j = i + scheme_len;
            while j < bytes.len() && bytes[j].is_ascii_whitespace() {
                j += 1;
            }
            let tok_start = j;
            while j < bytes.len() && is_token_char(bytes[j]) {
                j += 1;
            }
            if j - tok_start >= 8 {
                out.push_str(&input[i..tok_start]);
                out.push_str(REDACTED);
                i = j;
                continue;
            }
        }
        if let Some(ch) = input[i..].chars().next() {
            out.push(ch);
            i += ch.len_utf8();
        } else {
            break;
        }
    }
    out
}

fn redact_url_userinfo(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    let mut rest = input;
    while let Some(pos) = find_http_scheme(rest) {
        out.push_str(&rest[..pos]);
        let after = &rest[pos..];
        let scheme_end = after.find("://").map(|idx| idx + 3).unwrap_or(0);
        out.push_str(&after[..scheme_end]);
        let body = &after[scheme_end..];
        let authority_end = body
            .find(|c: char| c == '/' || c.is_whitespace())
            .unwrap_or(body.len());
        let authority = &body[..authority_end];
        if let Some(at_pos) = authority.find('@') {
            let userinfo = &authority[..at_pos];
            if let Some(colon) = userinfo.find(':') {
                let user = &userinfo[..colon];
                if !user.is_empty() && colon + 1 < userinfo.len() {
                    out.push_str(user);
                    out.push(':');
                    out.push_str(REDACTED);
                    out.push_str(&authority[at_pos..]);
                    rest = &body[authority_end..];
                    continue;
                }
            }
        }
        out.push_str(authority);
        rest = &body[authority_end..];
    }
    out.push_str(rest);
    out
}

fn find_http_scheme(s: &str) -> Option<usize> {
    let http = s.find("http://");
    let https = s.find("https://");
    match (http, https) {
        (Some(a), Some(b)) => Some(a.min(b)),
        (a, b) => a.or(b),
    }
}

fn is_word_byte(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_'
}

fn redact_prefixed_tokens(input: &str) -> String {
    let bytes = input.as_bytes();
    let mut out = String::with_capacity(input.len());
    let mut i = 0;
    while i < bytes.len() {
        let at_boundary = i == 0 || !is_word_byte(bytes[i - 1]);
        if at_boundary {
            if let Some((consumed, replacement)) = match_known_token(&input[i..]) {
                out.push_str(replacement);
                i += consumed;
                continue;
            }
        }
        if let Some(ch) = input[i..].chars().next() {
            out.push(ch);
            i += ch.len_utf8();
        } else {
            break;
        }
    }
    out
}

fn match_known_token(slice: &str) -> Option<(usize, &'static str)> {
    // OpenAI / Anthropic API keys: sk-[ant-|proj-]?[A-Za-z0-9_-]{16,}
    if let Some(after) = slice.strip_prefix("sk-") {
        let body = after
            .strip_prefix("ant-")
            .or_else(|| after.strip_prefix("proj-"))
            .unwrap_or(after);
        let prefix_len = slice.len() - body.len();
        let len = body
            .bytes()
            .take_while(|b| b.is_ascii_alphanumeric() || *b == b'_' || *b == b'-')
            .count();
        if len >= 16 {
            return Some((prefix_len + len, "[REDACTED:API_KEY]"));
        }
    }
    // GitHub tokens
    for prefix in ["ghp_", "gho_", "ghu_", "ghs_", "ghr_"] {
        if let Some(body) = slice.strip_prefix(prefix) {
            let len = body.bytes().take_while(u8::is_ascii_alphanumeric).count();
            if len >= 20 {
                return Some((prefix.len() + len, "[REDACTED:GH_TOKEN]"));
            }
        }
    }
    if let Some(body) = slice.strip_prefix("github_pat_") {
        let len = body
            .bytes()
            .take_while(|b| b.is_ascii_alphanumeric() || *b == b'_')
            .count();
        if len >= 20 {
            return Some(("github_pat_".len() + len, "[REDACTED:GH_TOKEN]"));
        }
    }
    // AWS access key ID: AKIA[0-9A-Z]{16}
    if let Some(body) = slice.strip_prefix("AKIA") {
        let len = body
            .bytes()
            .take_while(|b| b.is_ascii_uppercase() || b.is_ascii_digit())
            .count();
        if len == 16 && (body.len() == 16 || !is_word_byte(body.as_bytes()[16])) {
            return Some((20, "[REDACTED:AWS_KEY]"));
        }
    }
    // Cloud access key ID: LTAI[A-Za-z0-9]{12,}
    if let Some(body) = slice.strip_prefix("LTAI") {
        let len = body.bytes().take_while(u8::is_ascii_alphanumeric).count();
        if len >= 12 {
            return Some((4 + len, "[REDACTED:CLOUD_KEY]"));
        }
    }
    None
}

fn is_sensitive_kv_ident(ident: &str) -> bool {
    let low = ident.to_ascii_lowercase();
    for suffix in [
        "api_key",
        "api-key",
        "apikey",
        "access_key",
        "access-key",
        "access_token",
        "access-token",
        "secret_key",
        "secret-key",
        "secret",
        "token",
        "password",
        "passwd",
    ] {
        if low == suffix || low.ends_with(&format!("_{suffix}")) {
            return true;
        }
    }
    false
}

fn redact_kv_secrets(input: &str) -> String {
    let bytes = input.as_bytes();
    let mut out = String::with_capacity(input.len());
    let mut i = 0;
    while i < bytes.len() {
        let at_boundary = i == 0 || !is_word_byte(bytes[i - 1]);
        if at_boundary && (bytes[i].is_ascii_alphabetic() || bytes[i] == b'_') {
            let mut key_end = i;
            while key_end < bytes.len()
                && (bytes[key_end].is_ascii_alphanumeric()
                    || bytes[key_end] == b'_'
                    || bytes[key_end] == b'-')
            {
                key_end += 1;
            }
            let ident = &input[i..key_end];
            if is_sensitive_kv_ident(ident) {
                let mut j = key_end;
                while j < bytes.len() && bytes[j].is_ascii_whitespace() {
                    j += 1;
                }
                if j < bytes.len() && (bytes[j] == b'=' || bytes[j] == b':') {
                    j += 1;
                    while j < bytes.len() && bytes[j].is_ascii_whitespace() {
                        j += 1;
                    }
                    if j < bytes.len() && (bytes[j] == b'"' || bytes[j] == b'\'') {
                        j += 1;
                    }
                    let val_start = j;
                    while j < bytes.len()
                        && !bytes[j].is_ascii_whitespace()
                        && !matches!(bytes[j], b'"' | b'\'' | b',' | b';' | b'}' | b'{')
                    {
                        j += 1;
                    }
                    if j > val_start {
                        out.push_str(&input[i..val_start]);
                        out.push_str(REDACTED);
                        i = j;
                        continue;
                    }
                }
            }
        }
        if let Some(ch) = input[i..].chars().next() {
            out.push(ch);
            i += ch.len_utf8();
        } else {
            break;
        }
    }
    out
}

/// Validate that `raw_url` is an external HTTP(S) URL without embedded credentials,
/// internal hostnames, or non-public IP literals (RFC1918, loopback, link-local, etc.).
pub fn validate_public_http_url(raw_url: &str, allow_http: bool) -> Result<String> {
    let cleaned = raw_url.trim();
    if cleaned.is_empty() {
        return Err(NormaError::GuardrailViolation(
            "URL must be non-empty".to_string(),
        ));
    }
    let Some((scheme_raw, remainder)) = cleaned.split_once("://") else {
        return Err(NormaError::GuardrailViolation(format!(
            "URL is missing scheme: {raw_url:?}"
        )));
    };
    let scheme = scheme_raw.to_ascii_lowercase();
    if scheme != "https" && (!allow_http || scheme != "http") {
        return Err(NormaError::GuardrailViolation(format!(
            "URL scheme '{scheme_raw}' not permitted"
        )));
    }
    let authority_end = remainder.find(['/', '?', '#']).unwrap_or(remainder.len());
    let authority = &remainder[..authority_end];
    if authority.contains('@') {
        return Err(NormaError::GuardrailViolation(
            "URLs with embedded credentials are not permitted".to_string(),
        ));
    }
    let host_raw = extract_host(authority)?;
    let host = host_raw.to_ascii_lowercase();
    let host = host.trim_end_matches('.');
    if host.is_empty() {
        return Err(NormaError::GuardrailViolation(format!(
            "URL is missing a hostname: {raw_url:?}"
        )));
    }
    if BLOCKED_HOSTS.contains(&host)
        || host.ends_with(".localhost")
        || host.ends_with(".local")
        || host.ends_with(".internal")
    {
        return Err(NormaError::GuardrailViolation(format!(
            "SSRF guard blocked internal hostname '{host}'"
        )));
    }

    if let Ok(ip) = host.parse::<IpAddr>() {
        if is_non_public_ip(ip) {
            return Err(NormaError::GuardrailViolation(format!(
                "SSRF guard blocked non-public IP '{ip}'"
            )));
        }
    }
    Ok(cleaned.to_string())
}

fn extract_host(authority: &str) -> Result<&str> {
    if let Some(rest) = authority.strip_prefix('[') {
        let Some(end) = rest.find(']') else {
            return Err(NormaError::GuardrailViolation(
                "unterminated IPv6 host literal".to_string(),
            ));
        };
        Ok(&rest[..end])
    } else if let Some((host, _port)) = authority.rsplit_once(':') {
        Ok(host)
    } else {
        Ok(authority)
    }
}

fn is_non_public_ipv4(ip: Ipv4Addr) -> bool {
    let o = ip.octets();
    ip.is_private()
        || ip.is_loopback()
        || ip.is_link_local()
        || ip.is_broadcast()
        || ip.is_multicast()
        || ip.is_unspecified()
        || ip.is_documentation()
        || (o[0] == 100 && (o[1] & 0b1100_0000) == 64) // 100.64.0.0/10 CGNAT
        || o[0] >= 240 // 240.0.0.0/4 reserved
}

fn is_non_public_ipv6(ip: Ipv6Addr) -> bool {
    if let Some(v4) = ip.to_ipv4_mapped() {
        return is_non_public_ipv4(v4);
    }
    let segs = ip.segments();
    ip.is_loopback()
        || ip.is_multicast()
        || ip.is_unspecified()
        || (segs[0] & 0xfe00) == 0xfc00 // unique local fc00::/7
        || (segs[0] & 0xffc0) == 0xfe80 // link-local fe80::/10
}

fn is_non_public_ip(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => is_non_public_ipv4(v4),
        IpAddr::V6(v6) => is_non_public_ipv6(v6),
    }
}

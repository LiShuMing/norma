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

const PEM_BEGIN: &str = "-----BEGIN ";
const PEM_END: &str = "-----END ";
const PEM_KEY_SUFFIX: &str = "PRIVATE KEY";
const PEM_TRAILER: &str = "-----";

fn is_pem_label_byte(b: u8) -> bool {
    b.is_ascii_uppercase() || b.is_ascii_digit() || b == b' '
}

fn match_pem_marker_end(input: &str, start: usize, prefix: &str) -> Option<usize> {
    let bytes = input.as_bytes();
    let label_start = start + prefix.len();
    let mut j = label_start;
    while j < bytes.len() && is_pem_label_byte(bytes[j]) {
        j += 1;
    }
    let label = &input[label_start..j];
    if label.ends_with(PEM_KEY_SUFFIX) && input[j..].starts_with(PEM_TRAILER) {
        Some(j + PEM_TRAILER.len())
    } else {
        None
    }
}

fn find_next_pem_footer_end(input: &str, mut search: usize) -> Option<usize> {
    while let Some(rel) = input[search..].find(PEM_END) {
        let end_idx = search + rel;
        if let Some(footer_end) = match_pem_marker_end(input, end_idx, PEM_END) {
            return Some(footer_end);
        }
        search = end_idx + PEM_END.len();
    }
    None
}

fn redact_pem_blocks(input: &str) -> String {
    if !input.contains(PEM_BEGIN) {
        return input.to_string();
    }
    let mut out = String::with_capacity(input.len());
    let mut pos = 0;
    while let Some(rel) = input[pos..].find(PEM_BEGIN) {
        let begin_idx = pos + rel;
        let Some(header_end) = match_pem_marker_end(input, begin_idx, PEM_BEGIN) else {
            let advance = begin_idx + PEM_BEGIN.len();
            out.push_str(&input[pos..advance]);
            pos = advance;
            continue;
        };
        let Some(footer_end) = find_next_pem_footer_end(input, header_end) else {
            // No closing PRIVATE KEY footer exists anywhere in the remaining text.
            out.push_str(&input[pos..]);
            return out;
        };
        out.push_str(&input[pos..begin_idx]);
        out.push_str("[REDACTED:PRIVATE_KEY]");
        pos = footer_end;
    }
    out.push_str(&input[pos..]);
    out
}

fn is_bearer_token_char(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'~' | b'+' | b'/' | b'=' | b'-')
}

fn is_basic_token_char(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'+' | b'/' | b'=')
}

fn redact_auth_scheme(input: &str, scheme: &str) -> String {
    let bytes = input.as_bytes();
    let scheme_bytes = scheme.as_bytes();
    let scheme_len = scheme_bytes.len();
    let is_token = if scheme.eq_ignore_ascii_case("Basic") {
        is_basic_token_char
    } else {
        is_bearer_token_char
    };
    let mut out = String::with_capacity(input.len());
    let mut i = 0;
    while i < bytes.len() {
        if i + scheme_len < bytes.len()
            && bytes[i..i + scheme_len].eq_ignore_ascii_case(scheme_bytes)
            && bytes[i + scheme_len].is_ascii_whitespace()
        {
            let mut j = i + scheme_len;
            while j < bytes.len() && bytes[j].is_ascii_whitespace() {
                j += 1;
            }
            let tok_start = j;
            while j < bytes.len() && is_token(bytes[j]) {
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
            .find(|c: char| matches!(c, '/' | '?' | '#') || c.is_whitespace())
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
        "accesskey",
        "access_token",
        "access-token",
        "accesstoken",
        "secret_key",
        "secret-key",
        "secretkey",
        "secret",
        "token",
        "password",
        "passwd",
    ] {
        if low.ends_with(suffix) {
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
        if at_boundary && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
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
    if cleaned.bytes().any(|b| b < 0x20 || b == 0x7f) {
        return Err(NormaError::GuardrailViolation(format!(
            "URL contains control characters: {raw_url:?}"
        )));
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
    if authority.chars().any(|c| c.is_whitespace() || c == '\\') {
        return Err(NormaError::GuardrailViolation(format!(
            "URL authority contains invalid characters: {raw_url:?}"
        )));
    }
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
    if host.contains('%') {
        return Err(NormaError::GuardrailViolation(format!(
            "SSRF guard blocked zoned IPv6 host '{host}'"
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
        return Ok(cleaned.to_string());
    }
    if let Some(ip) = parse_alternative_ipv4(host)? {
        if is_non_public_ipv4(ip) {
            return Err(NormaError::GuardrailViolation(format!(
                "SSRF guard blocked non-public IP '{ip}'"
            )));
        }
    }
    Ok(cleaned.to_string())
}

fn validate_port_str(port: &str) -> Result<()> {
    if port.is_empty() {
        return Ok(());
    }
    if !port.bytes().all(|b| b.is_ascii_digit()) || port.parse::<u16>().is_err() {
        return Err(NormaError::GuardrailViolation(format!(
            "invalid port: {port:?}"
        )));
    }
    Ok(())
}

fn extract_host(authority: &str) -> Result<&str> {
    if let Some(rest) = authority.strip_prefix('[') {
        let Some(end) = rest.find(']') else {
            return Err(NormaError::GuardrailViolation(
                "unterminated IPv6 host literal".to_string(),
            ));
        };
        let host = &rest[..end];
        let after = &rest[end + 1..];
        if !after.is_empty() {
            let Some(port) = after.strip_prefix(':') else {
                return Err(NormaError::GuardrailViolation(format!(
                    "invalid trailing authority after IPv6 literal: {after:?}"
                )));
            };
            validate_port_str(port)?;
        }
        if host.contains('%') {
            return Err(NormaError::GuardrailViolation(format!(
                "SSRF guard blocked zoned IPv6 host '{host}'"
            )));
        }
        if host.parse::<Ipv6Addr>().is_err() {
            return Err(NormaError::GuardrailViolation(format!(
                "invalid IPv6 host literal: {host:?}"
            )));
        }
        return Ok(host);
    }
    if authority.contains('[') || authority.contains(']') {
        return Err(NormaError::GuardrailViolation(format!(
            "invalid brackets in authority: {authority:?}"
        )));
    }
    if let Some((host, port)) = authority.rsplit_once(':') {
        if host.contains(':') {
            return Err(NormaError::GuardrailViolation(format!(
                "unbracketed IPv6 host literal: {authority:?}"
            )));
        }
        validate_port_str(port)?;
        return Ok(host);
    }
    Ok(authority)
}

enum IPv4Part {
    NonNumeric,
    Valid(u64),
    InvalidNumeric,
}

fn parse_ipv4_part(part: &str) -> IPv4Part {
    if part.is_empty() {
        return IPv4Part::NonNumeric;
    }
    let low = part.to_ascii_lowercase();
    if let Some(digits) = low.strip_prefix("0x") {
        if digits.is_empty() {
            return IPv4Part::Valid(0);
        }
        if !digits.bytes().all(|b| b.is_ascii_hexdigit()) {
            return IPv4Part::NonNumeric;
        }
        return u64::from_str_radix(digits, 16)
            .map(IPv4Part::Valid)
            .unwrap_or(IPv4Part::InvalidNumeric);
    }
    if low.starts_with('0') && low.len() > 1 {
        if !low.bytes().all(|b| b.is_ascii_digit()) {
            return IPv4Part::NonNumeric;
        }
        if !low.bytes().all(|b| (b'0'..=b'7').contains(&b)) {
            return IPv4Part::InvalidNumeric;
        }
        return u64::from_str_radix(&low, 8)
            .map(IPv4Part::Valid)
            .unwrap_or(IPv4Part::InvalidNumeric);
    }
    if !low.bytes().all(|b| b.is_ascii_digit()) {
        return IPv4Part::NonNumeric;
    }
    low.parse::<u64>()
        .map(IPv4Part::Valid)
        .unwrap_or(IPv4Part::InvalidNumeric)
}

fn parse_alternative_ipv4(host: &str) -> Result<Option<Ipv4Addr>> {
    let parts: Vec<&str> = host.split('.').collect();
    let Some(&last) = parts.last() else {
        return Ok(None);
    };
    if matches!(parse_ipv4_part(last), IPv4Part::NonNumeric) {
        return Ok(None);
    }
    if parts.len() > 4 {
        return Err(NormaError::GuardrailViolation(format!(
            "SSRF guard blocked invalid numeric IPv4 host '{host}'"
        )));
    }
    let mut nums = Vec::with_capacity(parts.len());
    for part in &parts {
        match parse_ipv4_part(part) {
            IPv4Part::Valid(val) => nums.push(val),
            IPv4Part::NonNumeric | IPv4Part::InvalidNumeric => {
                return Err(NormaError::GuardrailViolation(format!(
                    "SSRF guard blocked invalid numeric IPv4 host '{host}'"
                )));
            }
        }
    }
    for &val in &nums[..nums.len() - 1] {
        if val > 255 {
            return Err(NormaError::GuardrailViolation(format!(
                "SSRF guard blocked invalid numeric IPv4 host '{host}'"
            )));
        }
    }
    let max_last: u64 = 1u64 << (8 * (5 - nums.len()));
    let Some(&last_val) = nums.last() else {
        return Ok(None);
    };
    if last_val >= max_last {
        return Err(NormaError::GuardrailViolation(format!(
            "SSRF guard blocked invalid numeric IPv4 host '{host}'"
        )));
    }
    let mut ipv4 = last_val;
    for (idx, &val) in nums[..nums.len() - 1].iter().enumerate() {
        ipv4 += val << (8 * (3 - idx));
    }
    Ok(Some(Ipv4Addr::from(ipv4 as u32)))
}

fn is_non_public_ipv4(ip: Ipv4Addr) -> bool {
    let o = ip.octets();
    let (a, b, c) = (o[0], o[1], o[2]);
    a == 0
        || a == 10
        || (a == 100 && (64..=127).contains(&b))
        || a == 127
        || (a == 169 && b == 254)
        || (a == 172 && (16..=31).contains(&b))
        || (a == 192 && b == 0 && c == 0)
        || (a == 192 && b == 0 && c == 2)
        || (a == 192 && b == 168)
        || (a == 198 && (b == 18 || b == 19))
        || (a == 198 && b == 51 && c == 100)
        || (a == 203 && b == 0 && c == 113)
        || a >= 224
}

fn is_non_public_ipv6(ip: Ipv6Addr) -> bool {
    if let Some(v4) = ip.to_ipv4_mapped() {
        return is_non_public_ipv4(v4);
    }
    let s = ip.segments();
    // ::/96 (covers ::/128, ::1/128, and IPv4-compatible ::a.b.c.d)
    if s[0] == 0 && s[1] == 0 && s[2] == 0 && s[3] == 0 && s[4] == 0 && s[5] == 0 {
        return true;
    }
    // 64:ff9b::/96 (NAT64 well-known) and 64:ff9b:1::/48 (NAT64 local-use)
    if s[0] == 0x0064
        && s[1] == 0xff9b
        && ((s[2] == 0 && s[3] == 0 && s[4] == 0 && s[5] == 0) || s[2] == 0x0001)
    {
        return true;
    }
    // 100::/64 (discard-only) and 2001:db8::/32 (documentation)
    if (s[0] == 0x0100 && s[1] == 0 && s[2] == 0 && s[3] == 0) || (s[0] == 0x2001 && s[1] == 0x0db8)
    {
        return true;
    }
    (s[0] & 0xfe00) == 0xfc00 // unique local fc00::/7
        || (s[0] & 0xffc0) == 0xfe80 // link-local fe80::/10
        || (s[0] & 0xff00) == 0xff00 // multicast ff00::/8
}

fn is_non_public_ip(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => is_non_public_ipv4(v4),
        IpAddr::V6(v6) => is_non_public_ipv6(v6),
    }
}

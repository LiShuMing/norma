// Package security provides secret redaction and SSRF URL validation guardrails.
package security

import (
	"errors"
	"fmt"
	"net/netip"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"unicode"
)

const redactedMarker = "[REDACTED]"

// ErrGuardrailViolation is returned when an unsafe URL or input is blocked.
var ErrGuardrailViolation = errors.New("guardrail violation")

// RedactionRule defines a single regex-based secret redaction rule.
type RedactionRule struct {
	Name        string
	Pattern     *regexp.Regexp
	Replacement string
}

// DefaultSensitiveKeys matches the standard sensitive field names redacted by Norma.
var DefaultSensitiveKeys = []string{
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
}

// DefaultRedactionRules returns the standard Norma regex redaction rules.
func DefaultRedactionRules() []RedactionRule {
	return []RedactionRule{
		{
			Name:        "pem_private_key",
			Pattern:     regexp.MustCompile(`(?s)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----`),
			Replacement: "[REDACTED:PRIVATE_KEY]",
		},
		{
			Name:        "bearer_token",
			Pattern:     regexp.MustCompile(`(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}`),
			Replacement: "${1}" + redactedMarker,
		},
		{
			Name:        "basic_auth",
			Pattern:     regexp.MustCompile(`(?i)(Basic\s+)[A-Za-z0-9+/=]{8,}`),
			Replacement: "${1}" + redactedMarker,
		},
		{
			Name:        "url_userinfo",
			Pattern:     regexp.MustCompile(`(https?://)([^/\s:@]+):([^/\s@]+)@`),
			Replacement: "${1}${2}:" + redactedMarker + "@",
		},
		{
			Name:        "openai_or_anthropic_key",
			Pattern:     regexp.MustCompile(`\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}\b`),
			Replacement: "[REDACTED:API_KEY]",
		},
		{
			Name:        "github_token",
			Pattern:     regexp.MustCompile(`\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b`),
			Replacement: "[REDACTED:GH_TOKEN]",
		},
		{
			Name:        "aws_access_key",
			Pattern:     regexp.MustCompile(`\bAKIA[0-9A-Z]{16}\b`),
			Replacement: "[REDACTED:AWS_KEY]",
		},
		{
			Name:        "cloud_access_key",
			Pattern:     regexp.MustCompile(`\bLTAI[A-Za-z0-9]{12,}\b`),
			Replacement: "[REDACTED:CLOUD_KEY]",
		},
		{
			Name:        "kv_secret",
			Pattern:     regexp.MustCompile(`(?i)\b([A-Z0-9_]*(?:api[_-]?key|access[_-]?key|access[_-]?token|secret[_-]?key|secret|token|password|passwd))\b(\s*[:=]\s*["']?)([^\s"',;}{]+)`),
			Replacement: "${1}${2}" + redactedMarker,
		},
	}
}

// Redactor applies key-based and regex-based secret redaction without mutating inputs.
type Redactor struct {
	rules         []RedactionRule
	sensitiveKeys map[string]struct{}
}

// NewRedactor creates a Redactor using Norma's default rules and sensitive keys.
func NewRedactor() *Redactor {
	keys := make(map[string]struct{}, len(DefaultSensitiveKeys))
	for _, k := range DefaultSensitiveKeys {
		keys[strings.ToLower(k)] = struct{}{}
	}
	return &Redactor{
		rules:         DefaultRedactionRules(),
		sensitiveKeys: keys,
	}
}

// RedactText returns a copy of text with exact extraSecrets and configured regex rules redacted.
func (r *Redactor) RedactText(text string, extraSecrets ...string) string {
	result := text
	for _, secret := range extraSecrets {
		if secret != "" {
			result = strings.ReplaceAll(result, secret, redactedMarker)
		}
	}
	for _, rule := range r.rules {
		result = rule.Pattern.ReplaceAllString(result, rule.Replacement)
	}
	return result
}

// RedactMap returns a deep-copied map with sensitive keys and secret-bearing values redacted.
func (r *Redactor) RedactMap(data map[string]any) map[string]any {
	cleaned := make(map[string]any, len(data))
	for k, v := range data {
		if _, sensitive := r.sensitiveKeys[strings.ToLower(k)]; sensitive {
			cleaned[k] = redactedMarker
			continue
		}
		cleaned[k] = r.redactValue(v)
	}
	return cleaned
}

func (r *Redactor) redactValue(v any) any {
	switch typed := v.(type) {
	case string:
		return r.RedactText(typed)
	case map[string]any:
		return r.RedactMap(typed)
	case []any:
		out := make([]any, len(typed))
		for i, item := range typed {
			out[i] = r.redactValue(item)
		}
		return out
	case []string:
		out := make([]string, len(typed))
		for i, item := range typed {
			out[i] = r.RedactText(item)
		}
		return out
	default:
		return v
	}
}

var blockedHosts = map[string]struct{}{
	"localhost":                {},
	"localhost.localdomain":    {},
	"ip6-localhost":            {},
	"ip6-loopback":             {},
	"metadata.google.internal": {},
}

type ipv4PartKind int

const (
	ipv4PartNonNumeric ipv4PartKind = iota
	ipv4PartValid
	ipv4PartInvalidNumeric
)

func parseIPv4Part(part string) (ipv4PartKind, uint64) {
	if part == "" {
		return ipv4PartNonNumeric, 0
	}
	low := strings.ToLower(part)
	if strings.HasPrefix(low, "0x") {
		digits := low[2:]
		if digits == "" {
			return ipv4PartValid, 0
		}
		for i := 0; i < len(digits); i++ {
			c := digits[i]
			if (c < '0' || c > '9') && (c < 'a' || c > 'f') {
				return ipv4PartNonNumeric, 0
			}
		}
		val, err := strconv.ParseUint(digits, 16, 64)
		if err != nil {
			return ipv4PartInvalidNumeric, 0
		}
		return ipv4PartValid, val
	}
	if strings.HasPrefix(low, "0") && len(low) > 1 {
		allDigits := true
		allOctal := true
		for i := 0; i < len(low); i++ {
			c := low[i]
			if c < '0' || c > '9' {
				allDigits = false
				break
			}
			if c > '7' {
				allOctal = false
			}
		}
		if !allDigits {
			return ipv4PartNonNumeric, 0
		}
		if !allOctal {
			return ipv4PartInvalidNumeric, 0
		}
		val, err := strconv.ParseUint(low, 8, 64)
		if err != nil {
			return ipv4PartInvalidNumeric, 0
		}
		return ipv4PartValid, val
	}
	for i := 0; i < len(low); i++ {
		if low[i] < '0' || low[i] > '9' {
			return ipv4PartNonNumeric, 0
		}
	}
	val, err := strconv.ParseUint(low, 10, 64)
	if err != nil {
		return ipv4PartInvalidNumeric, 0
	}
	return ipv4PartValid, val
}

// parseAlternativeIPv4 parses WHATWG / inet_aton numeric IPv4 literals (decimal, octal, hex, shorthand).
// Returns (addr, true, nil) for a valid IPv4 literal, (zero, false, nil) for ordinary DNS names,
// and an error when a numeric-ending host is a malformed IPv4 literal.
func parseAlternativeIPv4(host string) (netip.Addr, bool, error) {
	parts := strings.Split(host, ".")
	if len(parts) == 0 {
		return netip.Addr{}, false, nil
	}
	lastKind, _ := parseIPv4Part(parts[len(parts)-1])
	if lastKind == ipv4PartNonNumeric {
		return netip.Addr{}, false, nil
	}
	if len(parts) > 4 {
		return netip.Addr{}, false, fmt.Errorf("%w: SSRF guard blocked invalid numeric IPv4 host %q", ErrGuardrailViolation, host)
	}
	nums := make([]uint64, len(parts))
	for i, part := range parts {
		kind, val := parseIPv4Part(part)
		if kind != ipv4PartValid {
			return netip.Addr{}, false, fmt.Errorf("%w: SSRF guard blocked invalid numeric IPv4 host %q", ErrGuardrailViolation, host)
		}
		nums[i] = val
	}
	for i := 0; i < len(nums)-1; i++ {
		if nums[i] > 255 {
			return netip.Addr{}, false, fmt.Errorf("%w: SSRF guard blocked invalid numeric IPv4 host %q", ErrGuardrailViolation, host)
		}
	}
	maxLast := uint64(1) << (8 * (5 - len(nums)))
	if nums[len(nums)-1] >= maxLast {
		return netip.Addr{}, false, fmt.Errorf("%w: SSRF guard blocked invalid numeric IPv4 host %q", ErrGuardrailViolation, host)
	}
	ipv4 := nums[len(nums)-1]
	for i := 0; i < len(nums)-1; i++ {
		ipv4 += nums[i] << (8 * (3 - i))
	}
	octets := [4]byte{
		byte((ipv4 >> 24) & 0xff),
		byte((ipv4 >> 16) & 0xff),
		byte((ipv4 >> 8) & 0xff),
		byte(ipv4 & 0xff),
	}
	return netip.AddrFrom4(octets), true, nil
}

func isNonPublicIPv4(addr netip.Addr) bool {
	o := addr.As4()
	a, b, c := o[0], o[1], o[2]
	return a == 0 ||
		a == 10 ||
		(a == 100 && b >= 64 && b <= 127) ||
		a == 127 ||
		(a == 169 && b == 254) ||
		(a == 172 && b >= 16 && b <= 31) ||
		(a == 192 && b == 0 && c == 0) ||
		(a == 192 && b == 0 && c == 2) ||
		(a == 192 && b == 168) ||
		(a == 198 && (b == 18 || b == 19)) ||
		(a == 198 && b == 51 && c == 100) ||
		(a == 203 && b == 0 && c == 113) ||
		a >= 224
}

func isNonPublicAddr(addr netip.Addr) bool {
	if addr.Zone() != "" {
		return true
	}
	if addr.Is4() {
		return isNonPublicIPv4(addr)
	}
	if addr.Is4In6() {
		return isNonPublicIPv4(addr.Unmap())
	}
	b := addr.As16()
	s0 := uint16(b[0])<<8 | uint16(b[1])
	s1 := uint16(b[2])<<8 | uint16(b[3])
	s2 := uint16(b[4])<<8 | uint16(b[5])

	// ::/96 (covers ::/128, ::1/128, and IPv4-compatible ::a.b.c.d)
	if b[0] == 0 && b[1] == 0 && b[2] == 0 && b[3] == 0 &&
		b[4] == 0 && b[5] == 0 && b[6] == 0 && b[7] == 0 &&
		b[8] == 0 && b[9] == 0 && b[10] == 0 && b[11] == 0 {
		return true
	}
	// 64:ff9b::/96 (NAT64 well-known prefix)
	if s0 == 0x0064 && s1 == 0xff9b &&
		b[4] == 0 && b[5] == 0 && b[6] == 0 && b[7] == 0 &&
		b[8] == 0 && b[9] == 0 && b[10] == 0 && b[11] == 0 {
		return true
	}
	// 64:ff9b:1::/48 (NAT64 local-use prefix)
	if s0 == 0x0064 && s1 == 0xff9b && s2 == 0x0001 {
		return true
	}
	// 100::/64 (discard-only)
	if s0 == 0x0100 && b[2] == 0 && b[3] == 0 && b[4] == 0 && b[5] == 0 && b[6] == 0 && b[7] == 0 {
		return true
	}
	// 2001:db8::/32 (documentation)
	if s0 == 0x2001 && s1 == 0x0db8 {
		return true
	}
	// fc00::/7 (ULA), fe80::/10 (link-local), ff00::/8 (multicast)
	return (s0&0xfe00) == 0xfc00 ||
		(s0&0xffc0) == 0xfe80 ||
		(s0&0xff00) == 0xff00
}

// ValidatePublicHTTPURL verifies that rawURL is an external HTTP(S) URL without
// embedded credentials, internal hostnames, or non-public IP literals.
func ValidatePublicHTTPURL(rawURL string, allowHTTP bool) (string, error) {
	cleaned := strings.TrimSpace(rawURL)
	if cleaned == "" {
		return "", fmt.Errorf("%w: URL must be non-empty", ErrGuardrailViolation)
	}
	for _, r := range cleaned {
		if r < 0x20 || r == 0x7f {
			return "", fmt.Errorf("%w: URL contains control characters", ErrGuardrailViolation)
		}
	}
	parsed, err := url.Parse(cleaned)
	if err != nil {
		return "", fmt.Errorf("%w: invalid URL: %w", ErrGuardrailViolation, err)
	}
	scheme := strings.ToLower(parsed.Scheme)
	if scheme != "https" && (!allowHTTP || scheme != "http") {
		return "", fmt.Errorf("%w: URL scheme %q not permitted", ErrGuardrailViolation, parsed.Scheme)
	}
	if parsed.User != nil {
		return "", fmt.Errorf("%w: URLs with embedded credentials are not permitted", ErrGuardrailViolation)
	}
	for _, r := range parsed.Host {
		if unicode.IsSpace(r) || r == '\\' {
			return "", fmt.Errorf("%w: URL authority contains invalid characters", ErrGuardrailViolation)
		}
	}
	if port := parsed.Port(); port != "" {
		if _, portErr := strconv.ParseUint(port, 10, 16); portErr != nil {
			return "", fmt.Errorf("%w: invalid port %q", ErrGuardrailViolation, port)
		}
	}
	host := strings.TrimRight(strings.ToLower(strings.TrimSpace(parsed.Hostname())), ".")
	if host == "" {
		return "", fmt.Errorf("%w: URL is missing a hostname", ErrGuardrailViolation)
	}
	if strings.Contains(host, "%") {
		return "", fmt.Errorf("%w: SSRF guard blocked zoned IPv6 host %q", ErrGuardrailViolation, host)
	}
	if _, blocked := blockedHosts[host]; blocked ||
		strings.HasSuffix(host, ".localhost") ||
		strings.HasSuffix(host, ".local") ||
		strings.HasSuffix(host, ".internal") {
		return "", fmt.Errorf("%w: SSRF guard blocked internal hostname %q", ErrGuardrailViolation, host)
	}

	if addr, parseErr := netip.ParseAddr(host); parseErr == nil {
		if isNonPublicAddr(addr) {
			return "", fmt.Errorf("%w: SSRF guard blocked non-public IP %q", ErrGuardrailViolation, addr.Unmap().String())
		}
		return cleaned, nil
	}
	if addr, isIPv4, altErr := parseAlternativeIPv4(host); altErr != nil {
		return "", altErr
	} else if isIPv4 {
		if isNonPublicAddr(addr) {
			return "", fmt.Errorf("%w: SSRF guard blocked non-public IP %q", ErrGuardrailViolation, addr.String())
		}
	}
	return cleaned, nil
}

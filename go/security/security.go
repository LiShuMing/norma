// Package security provides secret redaction and SSRF URL validation guardrails.
package security

import (
	"errors"
	"fmt"
	"net/netip"
	"net/url"
	"regexp"
	"strings"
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

var cgnatPrefix = netip.MustParsePrefix("100.64.0.0/10")

// ValidatePublicHTTPURL verifies that rawURL is an external HTTP(S) URL without
// embedded credentials, internal hostnames, or non-public IP literals.
func ValidatePublicHTTPURL(rawURL string, allowHTTP bool) (string, error) {
	cleaned := strings.TrimSpace(rawURL)
	if cleaned == "" {
		return "", fmt.Errorf("%w: URL must be non-empty", ErrGuardrailViolation)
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
	host := strings.TrimSuffix(strings.ToLower(strings.TrimSpace(parsed.Hostname())), ".")
	if host == "" {
		return "", fmt.Errorf("%w: URL is missing a hostname", ErrGuardrailViolation)
	}
	if _, blocked := blockedHosts[host]; blocked ||
		strings.HasSuffix(host, ".localhost") ||
		strings.HasSuffix(host, ".local") ||
		strings.HasSuffix(host, ".internal") {
		return "", fmt.Errorf("%w: SSRF guard blocked internal hostname %q", ErrGuardrailViolation, host)
	}

	if addr, parseErr := netip.ParseAddr(host); parseErr == nil {
		addr = addr.Unmap()
		if addr.IsPrivate() ||
			addr.IsLoopback() ||
			addr.IsLinkLocalUnicast() ||
			addr.IsLinkLocalMulticast() ||
			addr.IsMulticast() ||
			addr.IsUnspecified() ||
			cgnatPrefix.Contains(addr) {
			return "", fmt.Errorf("%w: SSRF guard blocked non-public IP %q", ErrGuardrailViolation, addr.String())
		}
	}
	return cleaned, nil
}

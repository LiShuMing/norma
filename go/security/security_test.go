package security

import (
	"errors"
	"strings"
	"testing"
)

func TestRedactorTextAndMap(t *testing.T) {
	r := NewRedactor()
	sample := "Authorization: Bearer supersecret_token_99999 url=https://alice:pw123@example.com/a key=sk-ant-1234567890abcdef1234"
	redacted := r.RedactText(sample, "custom-secret-value")

	for _, leaked := range []string{"supersecret_token_99999", "pw123", "sk-ant-1234567890abcdef1234"} {
		if strings.Contains(redacted, leaked) {
			t.Fatalf("secret %q leaked in %q", leaked, redacted)
		}
	}
	if !strings.Contains(redacted, "alice:[REDACTED]@example.com") {
		t.Fatalf("expected url userinfo redaction, got %q", redacted)
	}

	input := map[string]any{
		"api_key": "raw-key",
		"nested": map[string]any{
			"note":     "token=abc123456789",
			"Password": "hidden",
		},
		"safe": "hello",
	}
	cleaned := r.RedactMap(input)
	if cleaned["api_key"] != "[REDACTED]" {
		t.Fatalf("expected api_key redacted, got %v", cleaned["api_key"])
	}
	if input["api_key"] != "raw-key" {
		t.Fatal("RedactMap mutated original input")
	}
	nested := cleaned["nested"].(map[string]any)
	if nested["Password"] != "[REDACTED]" {
		t.Fatalf("expected case-insensitive sensitive key redacted, got %v", nested["Password"])
	}
	if strings.Contains(nested["note"].(string), "abc123456789") {
		t.Fatalf("expected kv secret redacted, got %q", nested["note"])
	}
}

func TestValidatePublicHTTPURL(t *testing.T) {
	cases := []struct {
		name      string
		raw       string
		allowHTTP bool
		wantErr   bool
	}{
		{name: "valid_https", raw: "https://example.com/path?a=1", allowHTTP: false, wantErr: false},
		{name: "http_blocked_by_default", raw: "http://example.com/path", allowHTTP: false, wantErr: true},
		{name: "http_allowed_when_opted_in", raw: "http://example.com/path", allowHTTP: true, wantErr: false},
		{name: "embedded_userinfo", raw: "https://user:pass@example.com/", allowHTTP: false, wantErr: true},
		{name: "localhost_blocked", raw: "https://localhost/api", allowHTTP: false, wantErr: true},
		{name: "internal_suffix_blocked", raw: "https://svc.internal/api", allowHTTP: false, wantErr: true},
		{name: "loopback_ipv4_blocked", raw: "https://127.0.0.1/api", allowHTTP: false, wantErr: true},
		{name: "rfc1918_blocked", raw: "https://10.0.0.5/api", allowHTTP: false, wantErr: true},
		{name: "link_local_metadata_blocked", raw: "http://169.254.169.254/latest", allowHTTP: true, wantErr: true},
		{name: "ipv6_loopback_blocked", raw: "https://[::1]/api", allowHTTP: false, wantErr: true},
		{name: "public_ip_allowed", raw: "https://93.184.216.34/", allowHTTP: false, wantErr: false},
		// Bug 29 regressions: alternative IPv4 literals, trailing dots, zones, ranges, and controls.
		{name: "alt_ipv4_hex", raw: "https://0x7f000001/", allowHTTP: false, wantErr: true},
		{name: "alt_ipv4_decimal", raw: "https://2130706433/", allowHTTP: false, wantErr: true},
		{name: "alt_ipv4_octal", raw: "https://0177.0.0.1/", allowHTTP: false, wantErr: true},
		{name: "alt_ipv4_shorthand", raw: "https://127.1/", allowHTTP: false, wantErr: true},
		{name: "alt_ipv4_hex_dotted", raw: "http://0x7f.0.0.1/", allowHTTP: true, wantErr: true},
		{name: "alt_ipv4_hex_imds", raw: "http://0xa9fea9fe/latest", allowHTTP: true, wantErr: true},
		{name: "alt_ipv4_bare_0x", raw: "https://0x/", allowHTTP: false, wantErr: true},
		{name: "alt_ipv4_invalid_octal", raw: "https://0178.0.0.1/", allowHTTP: false, wantErr: true},
		{name: "alt_ipv4_five_parts", raw: "https://1.2.3.4.5/", allowHTTP: false, wantErr: true},
		{name: "alt_ipv4_numeric_tld", raw: "https://foo.123/", allowHTTP: false, wantErr: true},
		{name: "double_dot_localhost", raw: "https://localhost../api", allowHTTP: false, wantErr: true},
		{name: "double_dot_internal", raw: "https://svc.internal../api", allowHTTP: false, wantErr: true},
		{name: "double_dot_ipv4", raw: "https://127.0.0.1../api", allowHTTP: false, wantErr: true},
		{name: "double_dot_alt_ipv4", raw: "https://0x7f000001../api", allowHTTP: false, wantErr: true},
		{name: "ipv6_zone_link_local", raw: "https://[fe80::1%25eth0]/", allowHTTP: false, wantErr: true},
		{name: "ipv6_zone_loopback", raw: "https://[::1%25lo]/", allowHTTP: false, wantErr: true},
		{name: "unbracketed_ipv6", raw: "https://::1/api", allowHTTP: false, wantErr: true},
		{name: "whitespace_trailing_host", raw: "https://localhost /api", allowHTTP: false, wantErr: true},
		{name: "whitespace_leading_host", raw: "https:// 127.0.0.1/api", allowHTTP: false, wantErr: true},
		{name: "out_of_range_port", raw: "https://example.com:99999/api", allowHTTP: false, wantErr: true},
		{name: "range_0_8", raw: "https://0.0.0.1/", allowHTTP: false, wantErr: true},
		{name: "range_192_0_0", raw: "https://192.0.0.1/", allowHTTP: false, wantErr: true},
		{name: "range_192_0_2", raw: "https://192.0.2.1/", allowHTTP: false, wantErr: true},
		{name: "range_198_18", raw: "https://198.18.0.1/", allowHTTP: false, wantErr: true},
		{name: "range_198_51_100", raw: "https://198.51.100.1/", allowHTTP: false, wantErr: true},
		{name: "range_203_0_113", raw: "https://203.0.113.1/", allowHTTP: false, wantErr: true},
		{name: "range_224_multicast", raw: "https://224.0.0.1/", allowHTTP: false, wantErr: true},
		{name: "range_240_4", raw: "https://240.0.0.1/", allowHTTP: false, wantErr: true},
		{name: "range_broadcast", raw: "https://255.255.255.255/", allowHTTP: false, wantErr: true},
		{name: "range_nat64_loopback", raw: "https://[64:ff9b::127.0.0.1]/", allowHTTP: false, wantErr: true},
		{name: "range_nat64_local", raw: "https://[64:ff9b:1::1]/", allowHTTP: false, wantErr: true},
		{name: "range_ipv4_compat_loopback", raw: "https://[::127.0.0.1]/", allowHTTP: false, wantErr: true},
		{name: "range_ipv4_mapped_loopback", raw: "https://[::ffff:127.0.0.1]/", allowHTTP: false, wantErr: true},
		{name: "range_ipv6_doc", raw: "https://[2001:db8::1]/", allowHTTP: false, wantErr: true},
		{name: "public_ipv4_mapped_allowed", raw: "https://[::ffff:93.184.216.34]/", allowHTTP: false, wantErr: false},
		{name: "public_ipv6_allowed", raw: "https://[2606:2800:220:1:248:1893:25c8:1946]/", allowHTTP: false, wantErr: false},
		{name: "short_hextet_ipv6_not_ula", raw: "https://[00fc::1]/", allowHTTP: false, wantErr: false},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := ValidatePublicHTTPURL(tc.raw, tc.allowHTTP)
			if tc.wantErr {
				if !errors.Is(err, ErrGuardrailViolation) {
					t.Fatalf("expected ErrGuardrailViolation, got err=%v url=%q", err, got)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got == "" {
				t.Fatal("expected non-empty normalized URL")
			}
		})
	}
}

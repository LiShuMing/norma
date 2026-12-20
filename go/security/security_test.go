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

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

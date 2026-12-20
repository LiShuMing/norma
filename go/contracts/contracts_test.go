package contracts

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

type fixtureCase struct {
	Name   string          `json:"name"`
	Reason string          `json:"reason,omitempty"`
	Record json.RawMessage `json:"record"`
}

type fixtureFile struct {
	Schema  string        `json:"schema"`
	Valid   []fixtureCase `json:"valid"`
	Invalid []fixtureCase `json:"invalid"`
}

func loadFixture(t *testing.T, name string) fixtureFile {
	t.Helper()
	path := filepath.Join("..", "..", "contracts", "fixtures", name)
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read fixture %s: %v", path, err)
	}
	var f fixtureFile
	if err := json.Unmarshal(raw, &f); err != nil {
		t.Fatalf("unmarshal fixture %s: %v", path, err)
	}
	return f
}

func verifyFixture[T Validatable](t *testing.T, filename string) {
	t.Helper()
	fixture := loadFixture(t, filename)
	for _, tc := range fixture.Valid {
		t.Run(filename+"/valid/"+tc.Name, func(t *testing.T) {
			var parsed T
			if err := DecodeStrict(tc.Record, &parsed); err != nil {
				t.Fatalf("expected valid record, got error: %v", err)
			}
			encoded, err := json.Marshal(parsed)
			if err != nil {
				t.Fatalf("marshal roundtrip failed: %v", err)
			}
			var reparsed T
			if err := DecodeStrict(encoded, &reparsed); err != nil {
				t.Fatalf("roundtrip re-decode failed: %v", err)
			}
		})
	}
	for _, tc := range fixture.Invalid {
		t.Run(filename+"/invalid/"+tc.Name, func(t *testing.T) {
			var parsed T
			err := DecodeStrict(tc.Record, &parsed)
			if err == nil {
				t.Fatalf("expected validation error (%s), got nil", tc.Reason)
			}
			if !errors.Is(err, ErrValidation) {
				t.Fatalf("expected ErrValidation, got %v", err)
			}
		})
	}
}

func TestSharedGoldenFixtures(t *testing.T) {
	verifyFixture[VectorGeneration](t, "vector-generation-v1.json")
	verifyFixture[RecallRecord](t, "recall-record-v1.json")
	verifyFixture[UsageRecord](t, "llm-usage-v1.json")
	verifyFixture[SyncWatermark](t, "sync-watermark-v1.json")
}

func TestDecodeStrictRejectsUnknownField(t *testing.T) {
	payload := []byte(`{"schema_version":1,"stream_id":"s1","cursor":"1","updated_at":"2026-01-01T00:00:00Z","unexpected":true}`)
	var wm SyncWatermark
	if err := DecodeStrict(payload, &wm); !errors.Is(err, ErrValidation) {
		t.Fatalf("expected ErrValidation for unknown field, got %v", err)
	}
}

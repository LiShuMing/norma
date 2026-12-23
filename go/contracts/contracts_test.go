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

func TestContractDecodeStrictParityRegressions(t *testing.T) {
	// Bug 36: omitted RecallRecord optional fields receive schema defaults (confidence = 1.0).
	minimalRecall := []byte(`{"schema_version":1,"record_id":"r1","namespace":"notes","content":"fact","evidence_refs":["doc:1"],"created_at":"2026-01-15T10:00:00Z","updated_at":"2026-01-15T10:00:00Z"}`)
	var rec RecallRecord
	if err := DecodeStrict(minimalRecall, &rec); err != nil {
		t.Fatalf("minimal recall failed: %v", err)
	}
	if rec.Confidence != 1.0 || rec.TenantID != "default" || rec.Kind != "fact" || rec.Origin != "local" || rec.SourceMachineID != "local" {
		t.Fatalf("unexpected defaults: %+v", rec)
	}

	// Bug 36: schema-valid empty chunker_version is accepted.
	emptyChunker := []byte(`{"schema_version":1,"generation_id":"g1","namespace":"docs","model_id":"m1","dimension":128,"metric":"cosine","chunker_version":"","status":"active","created_at":"2026-01-15T08:00:00Z"}`)
	var vg VectorGeneration
	if err := DecodeStrict(emptyChunker, &vg); err != nil {
		t.Fatalf("expected empty chunker_version to succeed, got %v", err)
	}
	if vg.ChunkerVersion != "" {
		t.Fatalf("expected empty chunker_version, got %q", vg.ChunkerVersion)
	}

	// Bug 36: int64 > 2^53 preserved in SyncWatermark.
	bigWM := []byte(`{"schema_version":1,"stream_id":"s1","cursor":"c1","rows_synced":9007199254740993,"updated_at":"2026-01-15T12:00:00Z"}`)
	var wm SyncWatermark
	if err := DecodeStrict(bigWM, &wm); err != nil {
		t.Fatalf("expected int64 rows_synced to succeed, got %v", err)
	}
	if wm.RowsSynced != 9007199254740993 {
		t.Fatalf("expected exact 9007199254740993, got %d", wm.RowsSynced)
	}

	// Bug 36: omitted required fields, null non-nullable, uppercase keys, empty status, bad date-time, empty minLength:1.
	invalidUsage := map[string]string{
		"omitted_required": `{"schema_version":1,"usage_id":"u1","provider":"p","model":"m","operation":"chat","created_at":"2026-01-15T11:00:00Z"}`,
		"null_nonnullable": `{"schema_version":1,"usage_id":"u1","provider":"p","model":"m","operation":"chat","input_tokens":null,"output_tokens":0,"latency_ms":1.0,"created_at":"2026-01-15T11:00:00Z"}`,
		"empty_status":     `{"schema_version":1,"usage_id":"u1","provider":"p","model":"m","operation":"chat","input_tokens":1,"output_tokens":1,"latency_ms":1.0,"status":"","created_at":"2026-01-15T11:00:00Z"}`,
		"empty_namespace":  `{"schema_version":1,"usage_id":"u1","namespace":"","provider":"p","model":"m","operation":"chat","input_tokens":1,"output_tokens":1,"latency_ms":1.0,"created_at":"2026-01-15T11:00:00Z"}`,
	}
	for name, raw := range invalidUsage {
		t.Run("usage/"+name, func(t *testing.T) {
			var u UsageRecord
			if err := DecodeStrict([]byte(raw), &u); !errors.Is(err, ErrValidation) {
				t.Fatalf("expected ErrValidation for %s, got %v", name, err)
			}
		})
	}

	invalidWM := map[string]string{
		"omitted_cursor": `{"schema_version":1,"stream_id":"s1","updated_at":"2026-01-15T12:00:00Z"}`,
		"null_cursor":    `{"schema_version":1,"stream_id":"s1","cursor":null,"updated_at":"2026-01-15T12:00:00Z"}`,
		"null_metadata":  `{"schema_version":1,"stream_id":"s1","cursor":"1","metadata":null,"updated_at":"2026-01-15T12:00:00Z"}`,
		"uppercase_keys": `{"SCHEMA_VERSION":1,"STREAM_ID":"s1","CURSOR":"1","UPDATED_AT":"2026-01-15T12:00:00Z"}`,
		"overflow_int":   `{"schema_version":1,"stream_id":"s1","cursor":"1","rows_synced":99999999999999999999,"updated_at":"2026-01-15T12:00:00Z"}`,
	}
	for name, raw := range invalidWM {
		t.Run("watermark/"+name, func(t *testing.T) {
			var w SyncWatermark
			if err := DecodeStrict([]byte(raw), &w); !errors.Is(err, ErrValidation) {
				t.Fatalf("expected ErrValidation for %s, got %v", name, err)
			}
		})
	}

	invalidVG := map[string]string{
		"empty_tenant_id": `{"schema_version":1,"generation_id":"g1","tenant_id":"","namespace":"docs","model_id":"m1","dimension":128,"metric":"cosine","status":"active","created_at":"2026-01-15T08:00:00Z"}`,
		"bad_created_at":  `{"schema_version":1,"generation_id":"g1","namespace":"docs","model_id":"m1","dimension":128,"metric":"cosine","status":"active","created_at":"not-a-date"}`,
		"empty_activated": `{"schema_version":1,"generation_id":"g1","namespace":"docs","model_id":"m1","dimension":128,"metric":"cosine","status":"active","created_at":"2026-01-15T08:00:00Z","activated_at":""}`,
	}
	for name, raw := range invalidVG {
		t.Run("vg/"+name, func(t *testing.T) {
			var g VectorGeneration
			if err := DecodeStrict([]byte(raw), &g); !errors.Is(err, ErrValidation) {
				t.Fatalf("expected ErrValidation for %s, got %v", name, err)
			}
		})
	}
}

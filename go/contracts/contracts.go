// Package contracts defines Go models and strict validators matching Norma's
// cross-language JSON Schemas under contracts/*-v1.schema.json.
package contracts

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"strings"
)

// MaxVectorDimension is the upper bound enforced by vector-generation-v1.
const MaxVectorDimension = 16384

// ErrValidation indicates that a contract payload violated schema invariants.
var ErrValidation = errors.New("contract validation failed")

// VectorGeneration matches contracts/vector-generation-v1.schema.json.
type VectorGeneration struct {
	SchemaVersion   int     `json:"schema_version"`
	GenerationID    string  `json:"generation_id"`
	TenantID        string  `json:"tenant_id,omitempty"`
	Namespace       string  `json:"namespace"`
	ModelID         string  `json:"model_id"`
	Dimension       int     `json:"dimension"`
	Metric          string  `json:"metric"`
	ChunkerVersion  string  `json:"chunker_version,omitempty"`
	Status          string  `json:"status"`
	VectorCount     int     `json:"vector_count"`
	CreatedAt       string  `json:"created_at"`
	ActivatedAt     *string `json:"activated_at"`
	SourceMachineID string  `json:"source_machine_id,omitempty"`
}

// Validate checks VectorGeneration against vector-generation-v1 invariants.
func (v VectorGeneration) Validate() error {
	if v.SchemaVersion != 1 {
		return fmt.Errorf("%w: schema_version must be 1", ErrValidation)
	}
	if strings.TrimSpace(v.GenerationID) == "" {
		return fmt.Errorf("%w: generation_id must be non-empty", ErrValidation)
	}
	if strings.TrimSpace(v.Namespace) == "" {
		return fmt.Errorf("%w: namespace must be non-empty", ErrValidation)
	}
	if strings.TrimSpace(v.ModelID) == "" {
		return fmt.Errorf("%w: model_id must be non-empty", ErrValidation)
	}
	if v.Dimension < 1 || v.Dimension > MaxVectorDimension {
		return fmt.Errorf("%w: dimension must be in 1..%d", ErrValidation, MaxVectorDimension)
	}
	switch v.Metric {
	case "cosine", "dot", "l2":
	default:
		return fmt.Errorf("%w: unsupported metric %q", ErrValidation, v.Metric)
	}
	switch v.Status {
	case "building", "active", "retired", "failed":
	default:
		return fmt.Errorf("%w: unsupported status %q", ErrValidation, v.Status)
	}
	if v.VectorCount < 0 {
		return fmt.Errorf("%w: vector_count must be >= 0", ErrValidation)
	}
	if strings.TrimSpace(v.CreatedAt) == "" {
		return fmt.Errorf("%w: created_at must be non-empty", ErrValidation)
	}
	return nil
}

// RecallRecord matches contracts/recall-record-v1.schema.json.
type RecallRecord struct {
	SchemaVersion   int            `json:"schema_version"`
	RecordID        string         `json:"record_id"`
	TenantID        string         `json:"tenant_id,omitempty"`
	Namespace       string         `json:"namespace"`
	Kind            string         `json:"kind,omitempty"`
	Content         string         `json:"content"`
	EvidenceRefs    []string       `json:"evidence_refs"`
	Confidence      float64        `json:"confidence"`
	Metadata        map[string]any `json:"metadata,omitempty"`
	Tombstone       bool           `json:"tombstone"`
	Origin          string         `json:"origin,omitempty"`
	SourceMachineID string         `json:"source_machine_id,omitempty"`
	CreatedAt       string         `json:"created_at"`
	UpdatedAt       string         `json:"updated_at"`
}

// Validate checks RecallRecord against recall-record-v1 invariants.
func (r RecallRecord) Validate() error {
	if r.SchemaVersion != 1 {
		return fmt.Errorf("%w: schema_version must be 1", ErrValidation)
	}
	if strings.TrimSpace(r.RecordID) == "" {
		return fmt.Errorf("%w: record_id must be non-empty", ErrValidation)
	}
	if strings.TrimSpace(r.Namespace) == "" {
		return fmt.Errorf("%w: namespace must be non-empty", ErrValidation)
	}
	if strings.TrimSpace(r.Content) == "" {
		return fmt.Errorf("%w: content must be non-empty", ErrValidation)
	}
	if r.EvidenceRefs == nil {
		return fmt.Errorf("%w: evidence_refs is required", ErrValidation)
	}
	for _, ref := range r.EvidenceRefs {
		if ref == "" {
			return fmt.Errorf("%w: evidence_refs items must be non-empty", ErrValidation)
		}
	}
	if math.IsNaN(r.Confidence) || math.IsInf(r.Confidence, 0) || r.Confidence < 0.0 || r.Confidence > 1.0 {
		return fmt.Errorf("%w: confidence must be in [0.0, 1.0]", ErrValidation)
	}
	if strings.TrimSpace(r.CreatedAt) == "" || strings.TrimSpace(r.UpdatedAt) == "" {
		return fmt.Errorf("%w: created_at and updated_at must be non-empty", ErrValidation)
	}
	return nil
}

// UsageRecord matches contracts/llm-usage-v1.schema.json.
type UsageRecord struct {
	SchemaVersion     int     `json:"schema_version"`
	UsageID           string  `json:"usage_id"`
	TenantID          string  `json:"tenant_id,omitempty"`
	Namespace         string  `json:"namespace,omitempty"`
	Provider          string  `json:"provider"`
	Model             string  `json:"model"`
	Operation         string  `json:"operation"`
	InputTokens       int     `json:"input_tokens"`
	OutputTokens      int     `json:"output_tokens"`
	CachedInputTokens int     `json:"cached_input_tokens"`
	CostUSD           float64 `json:"cost_usd"`
	LatencyMS         float64 `json:"latency_ms"`
	CacheHit          bool    `json:"cache_hit"`
	Status            string  `json:"status,omitempty"`
	TraceID           *string `json:"trace_id"`
	CreatedAt         string  `json:"created_at"`
}

// Validate checks UsageRecord against llm-usage-v1 invariants.
func (u UsageRecord) Validate() error {
	if u.SchemaVersion != 1 {
		return fmt.Errorf("%w: schema_version must be 1", ErrValidation)
	}
	if strings.TrimSpace(u.UsageID) == "" {
		return fmt.Errorf("%w: usage_id must be non-empty", ErrValidation)
	}
	if strings.TrimSpace(u.Provider) == "" || strings.TrimSpace(u.Model) == "" {
		return fmt.Errorf("%w: provider and model must be non-empty", ErrValidation)
	}
	switch u.Operation {
	case "chat", "embedding", "rerank", "tool":
	default:
		return fmt.Errorf("%w: unsupported operation %q", ErrValidation, u.Operation)
	}
	if u.InputTokens < 0 || u.OutputTokens < 0 || u.CachedInputTokens < 0 {
		return fmt.Errorf("%w: token counts must be >= 0", ErrValidation)
	}
	if math.IsNaN(u.CostUSD) || math.IsInf(u.CostUSD, 0) || u.CostUSD < 0 {
		return fmt.Errorf("%w: cost_usd must be finite and >= 0", ErrValidation)
	}
	if math.IsNaN(u.LatencyMS) || math.IsInf(u.LatencyMS, 0) || u.LatencyMS < 0 {
		return fmt.Errorf("%w: latency_ms must be finite and >= 0", ErrValidation)
	}
	if u.Status != "" && u.Status != "ok" && u.Status != "error" {
		return fmt.Errorf("%w: unsupported status %q", ErrValidation, u.Status)
	}
	if strings.TrimSpace(u.CreatedAt) == "" {
		return fmt.Errorf("%w: created_at must be non-empty", ErrValidation)
	}
	return nil
}

// SyncWatermark matches contracts/sync-watermark-v1.schema.json.
type SyncWatermark struct {
	SchemaVersion   int            `json:"schema_version"`
	StreamID        string         `json:"stream_id"`
	TenantID        string         `json:"tenant_id,omitempty"`
	Namespace       string         `json:"namespace,omitempty"`
	SourceMachineID string         `json:"source_machine_id,omitempty"`
	Cursor          string         `json:"cursor"`
	ContentHash     *string        `json:"content_hash"`
	RowsSynced      int            `json:"rows_synced"`
	Metadata        map[string]any `json:"metadata,omitempty"`
	UpdatedAt       string         `json:"updated_at"`
}

// Validate checks SyncWatermark against sync-watermark-v1 invariants.
func (w SyncWatermark) Validate() error {
	if w.SchemaVersion != 1 {
		return fmt.Errorf("%w: schema_version must be 1", ErrValidation)
	}
	if strings.TrimSpace(w.StreamID) == "" {
		return fmt.Errorf("%w: stream_id must be non-empty", ErrValidation)
	}
	if w.RowsSynced < 0 {
		return fmt.Errorf("%w: rows_synced must be >= 0", ErrValidation)
	}
	if strings.TrimSpace(w.UpdatedAt) == "" {
		return fmt.Errorf("%w: updated_at must be non-empty", ErrValidation)
	}
	return nil
}

// Validatable is implemented by versioned contract records.
type Validatable interface {
	Validate() error
}

// DecodeStrict unmarshals a single JSON object rejecting unknown fields and trailing data,
// then runs Validate() on the decoded record.
func DecodeStrict[T Validatable](data []byte, dst *T) error {
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if err := dec.Decode(dst); err != nil {
		return fmt.Errorf("%w: %w", ErrValidation, err)
	}
	var trailing any
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		return fmt.Errorf("%w: unexpected trailing JSON data", ErrValidation)
	}
	return (*dst).Validate()
}

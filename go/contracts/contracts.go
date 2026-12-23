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
	"regexp"
	"strconv"
	"strings"
	"time"
)

// MaxVectorDimension is the upper bound enforced by vector-generation-v1.
const MaxVectorDimension = 16384

// ErrValidation indicates that a contract payload violated schema invariants.
var ErrValidation = errors.New("contract validation failed")

var rfc3339Re = regexp.MustCompile(
	`^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})$`,
)

func isValidRFC3339(value string) bool {
	if !rfc3339Re.MatchString(value) {
		return false
	}
	normalized := strings.Replace(value, "t", "T", 1)
	normalized = strings.Replace(normalized, "z", "Z", 1)
	_, err := time.Parse(time.RFC3339Nano, normalized)
	return err == nil
}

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
	if v.TenantID != "" && strings.TrimSpace(v.TenantID) == "" {
		return fmt.Errorf("%w: tenant_id must be non-empty", ErrValidation)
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
	if !isValidRFC3339(v.CreatedAt) {
		return fmt.Errorf("%w: created_at must be a valid RFC 3339 date-time", ErrValidation)
	}
	if v.ActivatedAt != nil && !isValidRFC3339(*v.ActivatedAt) {
		return fmt.Errorf("%w: activated_at must be a valid RFC 3339 date-time", ErrValidation)
	}
	if v.SourceMachineID != "" && strings.TrimSpace(v.SourceMachineID) == "" {
		return fmt.Errorf("%w: source_machine_id must be non-empty", ErrValidation)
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
	if r.TenantID != "" && strings.TrimSpace(r.TenantID) == "" {
		return fmt.Errorf("%w: tenant_id must be non-empty", ErrValidation)
	}
	if strings.TrimSpace(r.Namespace) == "" {
		return fmt.Errorf("%w: namespace must be non-empty", ErrValidation)
	}
	if r.Kind != "" && strings.TrimSpace(r.Kind) == "" {
		return fmt.Errorf("%w: kind must be non-empty", ErrValidation)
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
	if r.Origin != "" && strings.TrimSpace(r.Origin) == "" {
		return fmt.Errorf("%w: origin must be non-empty", ErrValidation)
	}
	if r.SourceMachineID != "" && strings.TrimSpace(r.SourceMachineID) == "" {
		return fmt.Errorf("%w: source_machine_id must be non-empty", ErrValidation)
	}
	if !isValidRFC3339(r.CreatedAt) || !isValidRFC3339(r.UpdatedAt) {
		return fmt.Errorf("%w: created_at and updated_at must be valid RFC 3339 date-times", ErrValidation)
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
	if u.TenantID != "" && strings.TrimSpace(u.TenantID) == "" {
		return fmt.Errorf("%w: tenant_id must be non-empty", ErrValidation)
	}
	if u.Namespace != "" && strings.TrimSpace(u.Namespace) == "" {
		return fmt.Errorf("%w: namespace must be non-empty", ErrValidation)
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
	if u.Status != "ok" && u.Status != "error" {
		return fmt.Errorf("%w: unsupported status %q", ErrValidation, u.Status)
	}
	if !isValidRFC3339(u.CreatedAt) {
		return fmt.Errorf("%w: created_at must be a valid RFC 3339 date-time", ErrValidation)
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
	if w.TenantID != "" && strings.TrimSpace(w.TenantID) == "" {
		return fmt.Errorf("%w: tenant_id must be non-empty", ErrValidation)
	}
	if w.Namespace != "" && strings.TrimSpace(w.Namespace) == "" {
		return fmt.Errorf("%w: namespace must be non-empty", ErrValidation)
	}
	if w.SourceMachineID != "" && strings.TrimSpace(w.SourceMachineID) == "" {
		return fmt.Errorf("%w: source_machine_id must be non-empty", ErrValidation)
	}
	if w.RowsSynced < 0 {
		return fmt.Errorf("%w: rows_synced must be >= 0", ErrValidation)
	}
	if !isValidRFC3339(w.UpdatedAt) {
		return fmt.Errorf("%w: updated_at must be a valid RFC 3339 date-time", ErrValidation)
	}
	return nil
}

// Validatable is implemented by versioned contract records.
type Validatable interface {
	Validate() error
}

func decodeStrictJSONObject(data []byte) (map[string]json.RawMessage, error) {
	dec := json.NewDecoder(bytes.NewReader(data))
	tok, err := dec.Token()
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrValidation, err)
	}
	delim, ok := tok.(json.Delim)
	if !ok || delim != '{' {
		return nil, fmt.Errorf("%w: expected JSON object", ErrValidation)
	}
	fields := make(map[string]json.RawMessage)
	for dec.More() {
		keyTok, keyErr := dec.Token()
		if keyErr != nil {
			return nil, fmt.Errorf("%w: %w", ErrValidation, keyErr)
		}
		key, isStr := keyTok.(string)
		if !isStr {
			return nil, fmt.Errorf("%w: object keys must be strings", ErrValidation)
		}
		if _, dup := fields[key]; dup {
			return nil, fmt.Errorf("%w: duplicate field %q", ErrValidation, key)
		}
		var raw json.RawMessage
		if valErr := dec.Decode(&raw); valErr != nil {
			return nil, fmt.Errorf("%w: %w", ErrValidation, valErr)
		}
		fields[key] = raw
	}
	endTok, endErr := dec.Token()
	if endErr != nil {
		return nil, fmt.Errorf("%w: %w", ErrValidation, endErr)
	}
	if endDelim, isDelim := endTok.(json.Delim); !isDelim || endDelim != '}' {
		return nil, fmt.Errorf("%w: expected closing '}'", ErrValidation)
	}
	var trailing any
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		return nil, fmt.Errorf("%w: unexpected trailing JSON data", ErrValidation)
	}
	return fields, nil
}

func rejectUnknownFields(fields map[string]json.RawMessage, allowed map[string]struct{}) error {
	for key := range fields {
		if _, ok := allowed[key]; !ok {
			return fmt.Errorf("%w: json: unknown field %q", ErrValidation, key)
		}
	}
	return nil
}

func parseStrictStringRaw(raw json.RawMessage, key string) (string, error) {
	trimmed := bytes.TrimSpace(raw)
	if len(trimmed) == 0 || trimmed[0] != '"' {
		return "", fmt.Errorf("%w: field %q must be a string", ErrValidation, key)
	}
	var out string
	if err := json.Unmarshal(trimmed, &out); err != nil {
		return "", fmt.Errorf("%w: field %q: %w", ErrValidation, key, err)
	}
	return out, nil
}

func reqNonEmptyString(fields map[string]json.RawMessage, key string) (string, error) {
	raw, ok := fields[key]
	if !ok {
		return "", fmt.Errorf("%w: missing required field %q", ErrValidation, key)
	}
	val, err := parseStrictStringRaw(raw, key)
	if err != nil {
		return "", err
	}
	if strings.TrimSpace(val) == "" {
		return "", fmt.Errorf("%w: field %q must be non-empty", ErrValidation, key)
	}
	return val, nil
}

func reqAnyString(fields map[string]json.RawMessage, key string) (string, error) {
	raw, ok := fields[key]
	if !ok {
		return "", fmt.Errorf("%w: missing required field %q", ErrValidation, key)
	}
	return parseStrictStringRaw(raw, key)
}

func optNonEmptyString(fields map[string]json.RawMessage, key string, fallback string) (string, error) {
	raw, ok := fields[key]
	if !ok {
		return fallback, nil
	}
	val, err := parseStrictStringRaw(raw, key)
	if err != nil {
		return "", err
	}
	if strings.TrimSpace(val) == "" {
		return "", fmt.Errorf("%w: field %q must be non-empty", ErrValidation, key)
	}
	return val, nil
}

func optAnyString(fields map[string]json.RawMessage, key string, fallback string) (string, error) {
	raw, ok := fields[key]
	if !ok {
		return fallback, nil
	}
	return parseStrictStringRaw(raw, key)
}

func optNullableString(fields map[string]json.RawMessage, key string) (*string, error) {
	raw, ok := fields[key]
	if !ok {
		return nil, nil
	}
	trimmed := bytes.TrimSpace(raw)
	if bytes.Equal(trimmed, []byte("null")) {
		return nil, nil
	}
	val, err := parseStrictStringRaw(trimmed, key)
	if err != nil {
		return nil, err
	}
	return &val, nil
}

func parseStrictIntRaw(raw json.RawMessage, key string) (int, error) {
	trimmed := strings.TrimSpace(string(raw))
	i, err := strconv.ParseInt(trimmed, 10, 64)
	if err != nil {
		return 0, fmt.Errorf("%w: field %q must be an integer", ErrValidation, key)
	}
	return int(i), nil
}

func reqInt(fields map[string]json.RawMessage, key string) (int, error) {
	raw, ok := fields[key]
	if !ok {
		return 0, fmt.Errorf("%w: missing required field %q", ErrValidation, key)
	}
	return parseStrictIntRaw(raw, key)
}

func optInt(fields map[string]json.RawMessage, key string, fallback int) (int, error) {
	raw, ok := fields[key]
	if !ok {
		return fallback, nil
	}
	return parseStrictIntRaw(raw, key)
}

func parseStrictFloatRaw(raw json.RawMessage, key string) (float64, error) {
	trimmed := bytes.TrimSpace(raw)
	if len(trimmed) == 0 || trimmed[0] == '"' || trimmed[0] == 'n' || trimmed[0] == 't' || trimmed[0] == 'f' || trimmed[0] == '[' || trimmed[0] == '{' {
		return 0, fmt.Errorf("%w: field %q must be a number", ErrValidation, key)
	}
	var val float64
	if err := json.Unmarshal(trimmed, &val); err != nil {
		return 0, fmt.Errorf("%w: field %q must be a number", ErrValidation, key)
	}
	if math.IsNaN(val) || math.IsInf(val, 0) {
		return 0, fmt.Errorf("%w: field %q must be finite", ErrValidation, key)
	}
	return val, nil
}

func reqFloat(fields map[string]json.RawMessage, key string) (float64, error) {
	raw, ok := fields[key]
	if !ok {
		return 0, fmt.Errorf("%w: missing required field %q", ErrValidation, key)
	}
	return parseStrictFloatRaw(raw, key)
}

func optFloat(fields map[string]json.RawMessage, key string, fallback float64) (float64, error) {
	raw, ok := fields[key]
	if !ok {
		return fallback, nil
	}
	return parseStrictFloatRaw(raw, key)
}

func optBool(fields map[string]json.RawMessage, key string, fallback bool) (bool, error) {
	raw, ok := fields[key]
	if !ok {
		return fallback, nil
	}
	trimmed := bytes.TrimSpace(raw)
	if bytes.Equal(trimmed, []byte("true")) {
		return true, nil
	}
	if bytes.Equal(trimmed, []byte("false")) {
		return false, nil
	}
	return false, fmt.Errorf("%w: field %q must be boolean", ErrValidation, key)
}

func optObject(fields map[string]json.RawMessage, key string) (map[string]any, error) {
	raw, ok := fields[key]
	if !ok {
		return map[string]any{}, nil
	}
	trimmed := bytes.TrimSpace(raw)
	if len(trimmed) == 0 || trimmed[0] != '{' {
		return nil, fmt.Errorf("%w: field %q must be an object", ErrValidation, key)
	}
	dec := json.NewDecoder(bytes.NewReader(trimmed))
	dec.UseNumber()
	var obj map[string]any
	if err := dec.Decode(&obj); err != nil || obj == nil {
		return nil, fmt.Errorf("%w: field %q must be an object", ErrValidation, key)
	}
	return obj, nil
}

func reqStringSlice(fields map[string]json.RawMessage, key string) ([]string, error) {
	raw, ok := fields[key]
	if !ok {
		return nil, fmt.Errorf("%w: missing required field %q", ErrValidation, key)
	}
	trimmed := bytes.TrimSpace(raw)
	if len(trimmed) == 0 || trimmed[0] != '[' {
		return nil, fmt.Errorf("%w: field %q must be an array", ErrValidation, key)
	}
	var rawItems []json.RawMessage
	if err := json.Unmarshal(trimmed, &rawItems); err != nil {
		return nil, fmt.Errorf("%w: field %q must be an array", ErrValidation, key)
	}
	out := make([]string, len(rawItems))
	for i, item := range rawItems {
		s, err := parseStrictStringRaw(item, key)
		if err != nil {
			return nil, fmt.Errorf("%w: %s items must be strings", ErrValidation, key)
		}
		out[i] = s
	}
	return out, nil
}

var vectorGenKeys = map[string]struct{}{
	"schema_version":    {},
	"generation_id":     {},
	"tenant_id":         {},
	"namespace":         {},
	"model_id":          {},
	"dimension":         {},
	"metric":            {},
	"chunker_version":   {},
	"status":            {},
	"vector_count":      {},
	"created_at":        {},
	"activated_at":      {},
	"source_machine_id": {},
}

func decodeVectorGenerationStrict(data []byte, dst *VectorGeneration) error {
	fields, err := decodeStrictJSONObject(data)
	if err != nil {
		return err
	}
	if err := rejectUnknownFields(fields, vectorGenKeys); err != nil {
		return err
	}
	schemaVersion, err := reqInt(fields, "schema_version")
	if err != nil {
		return err
	}
	generationID, err := reqNonEmptyString(fields, "generation_id")
	if err != nil {
		return err
	}
	tenantID, err := optNonEmptyString(fields, "tenant_id", "default")
	if err != nil {
		return err
	}
	namespace, err := reqNonEmptyString(fields, "namespace")
	if err != nil {
		return err
	}
	modelID, err := reqNonEmptyString(fields, "model_id")
	if err != nil {
		return err
	}
	dimension, err := reqInt(fields, "dimension")
	if err != nil {
		return err
	}
	metric, err := reqNonEmptyString(fields, "metric")
	if err != nil {
		return err
	}
	chunkerVersion, err := optAnyString(fields, "chunker_version", "v1")
	if err != nil {
		return err
	}
	status, err := reqNonEmptyString(fields, "status")
	if err != nil {
		return err
	}
	vectorCount, err := optInt(fields, "vector_count", 0)
	if err != nil {
		return err
	}
	createdAt, err := reqNonEmptyString(fields, "created_at")
	if err != nil {
		return err
	}
	activatedAt, err := optNullableString(fields, "activated_at")
	if err != nil {
		return err
	}
	sourceMachineID, err := optNonEmptyString(fields, "source_machine_id", "local")
	if err != nil {
		return err
	}
	rec := VectorGeneration{
		SchemaVersion:   schemaVersion,
		GenerationID:    generationID,
		TenantID:        tenantID,
		Namespace:       namespace,
		ModelID:         modelID,
		Dimension:       dimension,
		Metric:          metric,
		ChunkerVersion:  chunkerVersion,
		Status:          status,
		VectorCount:     vectorCount,
		CreatedAt:       createdAt,
		ActivatedAt:     activatedAt,
		SourceMachineID: sourceMachineID,
	}
	if err := rec.Validate(); err != nil {
		return err
	}
	*dst = rec
	return nil
}

var recallRecordKeys = map[string]struct{}{
	"schema_version":    {},
	"record_id":         {},
	"tenant_id":         {},
	"namespace":         {},
	"kind":              {},
	"content":           {},
	"evidence_refs":     {},
	"confidence":        {},
	"metadata":          {},
	"tombstone":         {},
	"origin":            {},
	"source_machine_id": {},
	"created_at":        {},
	"updated_at":        {},
}

func decodeRecallRecordStrict(data []byte, dst *RecallRecord) error {
	fields, err := decodeStrictJSONObject(data)
	if err != nil {
		return err
	}
	if err := rejectUnknownFields(fields, recallRecordKeys); err != nil {
		return err
	}
	schemaVersion, err := reqInt(fields, "schema_version")
	if err != nil {
		return err
	}
	recordID, err := reqNonEmptyString(fields, "record_id")
	if err != nil {
		return err
	}
	tenantID, err := optNonEmptyString(fields, "tenant_id", "default")
	if err != nil {
		return err
	}
	namespace, err := reqNonEmptyString(fields, "namespace")
	if err != nil {
		return err
	}
	kind, err := optNonEmptyString(fields, "kind", "fact")
	if err != nil {
		return err
	}
	content, err := reqNonEmptyString(fields, "content")
	if err != nil {
		return err
	}
	evidenceRefs, err := reqStringSlice(fields, "evidence_refs")
	if err != nil {
		return err
	}
	confidence, err := optFloat(fields, "confidence", 1.0)
	if err != nil {
		return err
	}
	metadata, err := optObject(fields, "metadata")
	if err != nil {
		return err
	}
	tombstone, err := optBool(fields, "tombstone", false)
	if err != nil {
		return err
	}
	origin, err := optNonEmptyString(fields, "origin", "local")
	if err != nil {
		return err
	}
	sourceMachineID, err := optNonEmptyString(fields, "source_machine_id", "local")
	if err != nil {
		return err
	}
	createdAt, err := reqNonEmptyString(fields, "created_at")
	if err != nil {
		return err
	}
	updatedAt, err := reqNonEmptyString(fields, "updated_at")
	if err != nil {
		return err
	}
	rec := RecallRecord{
		SchemaVersion:   schemaVersion,
		RecordID:        recordID,
		TenantID:        tenantID,
		Namespace:       namespace,
		Kind:            kind,
		Content:         content,
		EvidenceRefs:    evidenceRefs,
		Confidence:      confidence,
		Metadata:        metadata,
		Tombstone:       tombstone,
		Origin:          origin,
		SourceMachineID: sourceMachineID,
		CreatedAt:       createdAt,
		UpdatedAt:       updatedAt,
	}
	if err := rec.Validate(); err != nil {
		return err
	}
	*dst = rec
	return nil
}

var usageRecordKeys = map[string]struct{}{
	"schema_version":      {},
	"usage_id":            {},
	"tenant_id":           {},
	"namespace":           {},
	"provider":            {},
	"model":               {},
	"operation":           {},
	"input_tokens":        {},
	"output_tokens":       {},
	"cached_input_tokens": {},
	"cost_usd":            {},
	"latency_ms":          {},
	"cache_hit":           {},
	"status":              {},
	"trace_id":            {},
	"created_at":          {},
}

func decodeUsageRecordStrict(data []byte, dst *UsageRecord) error {
	fields, err := decodeStrictJSONObject(data)
	if err != nil {
		return err
	}
	if err := rejectUnknownFields(fields, usageRecordKeys); err != nil {
		return err
	}
	schemaVersion, err := reqInt(fields, "schema_version")
	if err != nil {
		return err
	}
	usageID, err := reqNonEmptyString(fields, "usage_id")
	if err != nil {
		return err
	}
	tenantID, err := optNonEmptyString(fields, "tenant_id", "default")
	if err != nil {
		return err
	}
	namespace, err := optNonEmptyString(fields, "namespace", "default")
	if err != nil {
		return err
	}
	provider, err := reqNonEmptyString(fields, "provider")
	if err != nil {
		return err
	}
	model, err := reqNonEmptyString(fields, "model")
	if err != nil {
		return err
	}
	operation, err := reqNonEmptyString(fields, "operation")
	if err != nil {
		return err
	}
	inputTokens, err := reqInt(fields, "input_tokens")
	if err != nil {
		return err
	}
	outputTokens, err := reqInt(fields, "output_tokens")
	if err != nil {
		return err
	}
	cachedInputTokens, err := optInt(fields, "cached_input_tokens", 0)
	if err != nil {
		return err
	}
	costUSD, err := optFloat(fields, "cost_usd", 0.0)
	if err != nil {
		return err
	}
	latencyMS, err := reqFloat(fields, "latency_ms")
	if err != nil {
		return err
	}
	cacheHit, err := optBool(fields, "cache_hit", false)
	if err != nil {
		return err
	}
	status, err := optNonEmptyString(fields, "status", "ok")
	if err != nil {
		return err
	}
	traceID, err := optNullableString(fields, "trace_id")
	if err != nil {
		return err
	}
	createdAt, err := reqNonEmptyString(fields, "created_at")
	if err != nil {
		return err
	}
	rec := UsageRecord{
		SchemaVersion:     schemaVersion,
		UsageID:           usageID,
		TenantID:          tenantID,
		Namespace:         namespace,
		Provider:          provider,
		Model:             model,
		Operation:         operation,
		InputTokens:       inputTokens,
		OutputTokens:      outputTokens,
		CachedInputTokens: cachedInputTokens,
		CostUSD:           costUSD,
		LatencyMS:         latencyMS,
		CacheHit:          cacheHit,
		Status:            status,
		TraceID:           traceID,
		CreatedAt:         createdAt,
	}
	if err := rec.Validate(); err != nil {
		return err
	}
	*dst = rec
	return nil
}

var syncWatermarkKeys = map[string]struct{}{
	"schema_version":    {},
	"stream_id":         {},
	"tenant_id":         {},
	"namespace":         {},
	"source_machine_id": {},
	"cursor":            {},
	"content_hash":      {},
	"rows_synced":       {},
	"metadata":          {},
	"updated_at":        {},
}

func decodeSyncWatermarkStrict(data []byte, dst *SyncWatermark) error {
	fields, err := decodeStrictJSONObject(data)
	if err != nil {
		return err
	}
	if err := rejectUnknownFields(fields, syncWatermarkKeys); err != nil {
		return err
	}
	schemaVersion, err := reqInt(fields, "schema_version")
	if err != nil {
		return err
	}
	streamID, err := reqNonEmptyString(fields, "stream_id")
	if err != nil {
		return err
	}
	tenantID, err := optNonEmptyString(fields, "tenant_id", "default")
	if err != nil {
		return err
	}
	namespace, err := optNonEmptyString(fields, "namespace", "default")
	if err != nil {
		return err
	}
	sourceMachineID, err := optNonEmptyString(fields, "source_machine_id", "local")
	if err != nil {
		return err
	}
	cursor, err := reqAnyString(fields, "cursor")
	if err != nil {
		return err
	}
	contentHash, err := optNullableString(fields, "content_hash")
	if err != nil {
		return err
	}
	rowsSynced, err := optInt(fields, "rows_synced", 0)
	if err != nil {
		return err
	}
	metadata, err := optObject(fields, "metadata")
	if err != nil {
		return err
	}
	updatedAt, err := reqNonEmptyString(fields, "updated_at")
	if err != nil {
		return err
	}
	rec := SyncWatermark{
		SchemaVersion:   schemaVersion,
		StreamID:        streamID,
		TenantID:        tenantID,
		Namespace:       namespace,
		SourceMachineID: sourceMachineID,
		Cursor:          cursor,
		ContentHash:     contentHash,
		RowsSynced:      rowsSynced,
		Metadata:        metadata,
		UpdatedAt:       updatedAt,
	}
	if err := rec.Validate(); err != nil {
		return err
	}
	*dst = rec
	return nil
}

// DecodeStrict unmarshals a single JSON object rejecting unknown fields, case-mismatched keys,
// missing required fields, null on non-nullable fields, and trailing data, then runs Validate().
func DecodeStrict[T Validatable](data []byte, dst *T) error {
	switch target := any(dst).(type) {
	case *VectorGeneration:
		return decodeVectorGenerationStrict(data, target)
	case *RecallRecord:
		return decodeRecallRecordStrict(data, target)
	case *UsageRecord:
		return decodeUsageRecordStrict(data, target)
	case *SyncWatermark:
		return decodeSyncWatermarkStrict(data, target)
	}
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

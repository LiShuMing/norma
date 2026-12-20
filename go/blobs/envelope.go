package blobs

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"time"

	"github.com/LiShuMing/norma/go/jobs"
)

// EnvelopeSchemaVersion is the current supported Envelope contract version.
const EnvelopeSchemaVersion = 1

// ErrEnvelope is returned when an envelope violates schema or payload SHA-256 integrity.
var ErrEnvelope = errors.New("envelope validation failed")

// CanonicalJSON serializes value deterministically (sorted keys, compact, unescaped UTF-8)
// matching Python's json.dumps(..., sort_keys=True, ensure_ascii=False, separators=(",", ":")).
func CanonicalJSON(value any) (string, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(value); err != nil {
		return "", err
	}
	return strings.TrimSuffix(buf.String(), "\n"), nil
}

// Envelope is a versioned provenance-bearing data envelope with SHA-256 payload integrity
// matching contracts/envelope-v1.schema.json.
type Envelope struct {
	SchemaVersion int            `json:"schema_version"`
	Kind          string         `json:"kind"`
	Producer      string         `json:"producer"`
	CreatedAt     string         `json:"created_at"`
	Provenance    map[string]any `json:"provenance"`
	PayloadSHA256 string         `json:"payload_sha256"`
	Payload       any            `json:"payload"`
}

// NewEnvelope constructs a verified Envelope and computes its canonical payload SHA-256.
func NewEnvelope(kind string, payload any, producer string, provenance map[string]any) (Envelope, error) {
	if producer == "" {
		producer = "norma"
	}
	if provenance == nil {
		provenance = map[string]any{}
	}
	canon, err := CanonicalJSON(payload)
	if err != nil {
		return Envelope{}, fmt.Errorf("%w: %w", ErrEnvelope, err)
	}
	env := Envelope{
		SchemaVersion: EnvelopeSchemaVersion,
		Kind:          kind,
		Producer:      producer,
		CreatedAt:     time.Now().UTC().Format("2006-01-02T15:04:05.000Z"),
		Provenance:    provenance,
		PayloadSHA256: SHA256Text(canon),
		Payload:       payload,
	}
	if err := env.Validate(); err != nil {
		return Envelope{}, err
	}
	return env, nil
}

// Validate checks schema version, required fields, and payload SHA-256 integrity (fail-closed).
func (e Envelope) Validate() error {
	if e.SchemaVersion != EnvelopeSchemaVersion {
		return fmt.Errorf(
			"%w: unsupported schema_version %d (expected %d)",
			ErrEnvelope,
			e.SchemaVersion,
			EnvelopeSchemaVersion,
		)
	}
	if strings.TrimSpace(e.Kind) == "" {
		return fmt.Errorf("%w: envelope kind must be non-empty", ErrEnvelope)
	}
	if strings.TrimSpace(e.Producer) == "" {
		return fmt.Errorf("%w: envelope producer must be non-empty", ErrEnvelope)
	}
	if strings.TrimSpace(e.CreatedAt) == "" {
		return fmt.Errorf("%w: envelope created_at must be non-empty", ErrEnvelope)
	}
	canon, err := CanonicalJSON(e.Payload)
	if err != nil {
		return fmt.Errorf("%w: %w", ErrEnvelope, err)
	}
	actual := SHA256Text(canon)
	if e.PayloadSHA256 != actual {
		return fmt.Errorf(
			"%w: payload_sha256 mismatch (declared=%s actual=%s)",
			ErrEnvelope,
			e.PayloadSHA256,
			actual,
		)
	}
	return nil
}

// DecodeEnvelope strictly decodes and verifies a JSON-encoded Envelope.
func DecodeEnvelope(data []byte) (Envelope, error) {
	var env Envelope
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&env); err != nil {
		return Envelope{}, fmt.Errorf("%w: %w", ErrEnvelope, err)
	}
	var trailing any
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Envelope{}, fmt.Errorf("%w: unexpected trailing JSON data", ErrEnvelope)
	}
	if env.Provenance == nil {
		env.Provenance = map[string]any{}
	}
	if err := env.Validate(); err != nil {
		return Envelope{}, err
	}
	return env, nil
}

// Dump atomically persists this Envelope as formatted UTF-8 JSON.
func (e Envelope) Dump(path string, fsync bool) error {
	if err := e.Validate(); err != nil {
		return err
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(e); err != nil {
		return fmt.Errorf("%w: %w", ErrEnvelope, err)
	}
	return jobs.AtomicWriteFile(path, buf.Bytes(), 0o644, fsync)
}

// Load reads and verifies an Envelope from disk.
func Load(path string) (Envelope, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return Envelope{}, fmt.Errorf("%w: %w", ErrEnvelope, err)
	}
	return DecodeEnvelope(raw)
}

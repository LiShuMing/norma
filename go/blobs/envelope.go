package blobs

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/LiShuMing/norma/go/jobs"
)

// EnvelopeSchemaVersion is the current supported Envelope contract version.
const EnvelopeSchemaVersion = 1

// ErrEnvelope is returned when an envelope violates schema or payload SHA-256 integrity.
var ErrEnvelope = errors.New("envelope validation failed")

const maxSafeIntFloat = 9007199254740992.0 // 2^53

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

func canonicalizeJSONValue(value any) (any, error) {
	switch v := value.(type) {
	case nil, bool, string:
		return v, nil
	case json.Number:
		s := v.String()
		if i, err := strconv.ParseInt(s, 10, 64); err == nil {
			return json.Number(strconv.FormatInt(i, 10)), nil
		}
		if u, err := strconv.ParseUint(s, 10, 64); err == nil {
			return json.Number(strconv.FormatUint(u, 10)), nil
		}
		f, err := strconv.ParseFloat(s, 64)
		if err != nil || math.IsNaN(f) || math.IsInf(f, 0) {
			return nil, fmt.Errorf("non-finite JSON number: %q", s)
		}
		if f == 0 {
			return json.Number("0"), nil
		}
		if math.Trunc(f) == f && math.Abs(f) <= maxSafeIntFloat {
			return json.Number(strconv.FormatInt(int64(f), 10)), nil
		}
		return f, nil
	case []any:
		out := make([]any, len(v))
		for i, item := range v {
			norm, err := canonicalizeJSONValue(item)
			if err != nil {
				return nil, err
			}
			out[i] = norm
		}
		return out, nil
	case map[string]any:
		out := make(map[string]any, len(v))
		for k, item := range v {
			norm, err := canonicalizeJSONValue(item)
			if err != nil {
				return nil, err
			}
			out[k] = norm
		}
		return out, nil
	default:
		return v, nil
	}
}

// CanonicalJSON serializes value deterministically (sorted keys, compact, unescaped UTF-8,
// canonical whole-number normalization, and exact 64-bit integer preservation) matching
// Python, Rust, and TypeScript.
func CanonicalJSON(value any) (string, error) {
	raw, err := json.Marshal(value)
	if err != nil {
		return "", err
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var generic any
	if err := dec.Decode(&generic); err != nil {
		return "", err
	}
	normalized, err := canonicalizeJSONValue(generic)
	if err != nil {
		return "", err
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(normalized); err != nil {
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
	if !isValidRFC3339(e.CreatedAt) {
		return fmt.Errorf("%w: envelope created_at must be a valid RFC 3339 date-time", ErrEnvelope)
	}
	if e.Provenance == nil {
		return fmt.Errorf("%w: envelope provenance must be an object", ErrEnvelope)
	}
	if !sha256Re.MatchString(e.PayloadSHA256) {
		return fmt.Errorf("%w: payload_sha256 must be a lowercase 64-hex SHA-256 digest", ErrEnvelope)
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

func decodeStrictEnvelopeObject(data []byte) (map[string]json.RawMessage, error) {
	dec := json.NewDecoder(bytes.NewReader(data))
	tok, err := dec.Token()
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrEnvelope, err)
	}
	delim, ok := tok.(json.Delim)
	if !ok || delim != '{' {
		return nil, fmt.Errorf("%w: envelope root must be a JSON object", ErrEnvelope)
	}
	fields := make(map[string]json.RawMessage)
	for dec.More() {
		keyTok, keyErr := dec.Token()
		if keyErr != nil {
			return nil, fmt.Errorf("%w: %w", ErrEnvelope, keyErr)
		}
		key, isStr := keyTok.(string)
		if !isStr {
			return nil, fmt.Errorf("%w: envelope keys must be strings", ErrEnvelope)
		}
		if _, dup := fields[key]; dup {
			return nil, fmt.Errorf("%w: duplicate envelope field %q", ErrEnvelope, key)
		}
		var raw json.RawMessage
		if valErr := dec.Decode(&raw); valErr != nil {
			return nil, fmt.Errorf("%w: %w", ErrEnvelope, valErr)
		}
		fields[key] = raw
	}
	endTok, endErr := dec.Token()
	if endErr != nil {
		return nil, fmt.Errorf("%w: %w", ErrEnvelope, endErr)
	}
	if endDelim, isDelim := endTok.(json.Delim); !isDelim || endDelim != '}' {
		return nil, fmt.Errorf("%w: expected closing '}'", ErrEnvelope)
	}
	var trailing any
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		return nil, fmt.Errorf("%w: unexpected trailing JSON data", ErrEnvelope)
	}
	return fields, nil
}

func parseEnvelopeStringField(fields map[string]json.RawMessage, key string) (string, error) {
	raw, ok := fields[key]
	if !ok {
		return "", fmt.Errorf("%w: missing required field %q", ErrEnvelope, key)
	}
	trimmed := bytes.TrimSpace(raw)
	if len(trimmed) == 0 || trimmed[0] != '"' {
		return "", fmt.Errorf("%w: field %q must be a string", ErrEnvelope, key)
	}
	var out string
	if err := json.Unmarshal(trimmed, &out); err != nil {
		return "", fmt.Errorf("%w: invalid field %q: %w", ErrEnvelope, key, err)
	}
	return out, nil
}

func parseEnvelopeIntField(fields map[string]json.RawMessage, key string) (int, error) {
	raw, ok := fields[key]
	if !ok {
		return 0, fmt.Errorf("%w: missing required field %q", ErrEnvelope, key)
	}
	trimmed := strings.TrimSpace(string(raw))
	i, err := strconv.ParseInt(trimmed, 10, 64)
	if err != nil {
		return 0, fmt.Errorf("%w: field %q must be an integer", ErrEnvelope, key)
	}
	return int(i), nil
}

var allowedEnvelopeKeys = map[string]struct{}{
	"schema_version": {},
	"kind":           {},
	"producer":       {},
	"created_at":     {},
	"provenance":     {},
	"payload_sha256": {},
	"payload":        {},
}

// DecodeEnvelope strictly decodes and verifies a JSON-encoded Envelope.
func DecodeEnvelope(data []byte) (Envelope, error) {
	fields, err := decodeStrictEnvelopeObject(data)
	if err != nil {
		return Envelope{}, err
	}
	for key := range fields {
		if _, allowed := allowedEnvelopeKeys[key]; !allowed {
			return Envelope{}, fmt.Errorf("%w: unknown envelope field %q", ErrEnvelope, key)
		}
	}
	schemaVersion, err := parseEnvelopeIntField(fields, "schema_version")
	if err != nil {
		return Envelope{}, err
	}
	kind, err := parseEnvelopeStringField(fields, "kind")
	if err != nil {
		return Envelope{}, err
	}
	producer, err := parseEnvelopeStringField(fields, "producer")
	if err != nil {
		return Envelope{}, err
	}
	createdAt, err := parseEnvelopeStringField(fields, "created_at")
	if err != nil {
		return Envelope{}, err
	}
	payloadSHA, err := parseEnvelopeStringField(fields, "payload_sha256")
	if err != nil {
		return Envelope{}, err
	}

	rawProv, ok := fields["provenance"]
	if !ok {
		return Envelope{}, fmt.Errorf("%w: missing required field %q", ErrEnvelope, "provenance")
	}
	trimmedProv := bytes.TrimSpace(rawProv)
	if len(trimmedProv) == 0 || trimmedProv[0] != '{' {
		return Envelope{}, fmt.Errorf("%w: envelope provenance must be an object", ErrEnvelope)
	}
	provDec := json.NewDecoder(bytes.NewReader(trimmedProv))
	provDec.UseNumber()
	var provenance map[string]any
	if err := provDec.Decode(&provenance); err != nil {
		return Envelope{}, fmt.Errorf("%w: invalid provenance: %w", ErrEnvelope, err)
	}
	if provenance == nil {
		return Envelope{}, fmt.Errorf("%w: envelope provenance must be an object", ErrEnvelope)
	}

	rawPayload, ok := fields["payload"]
	if !ok {
		return Envelope{}, fmt.Errorf("%w: missing required field %q", ErrEnvelope, "payload")
	}
	payloadDec := json.NewDecoder(bytes.NewReader(rawPayload))
	payloadDec.UseNumber()
	var payload any
	if err := payloadDec.Decode(&payload); err != nil {
		return Envelope{}, fmt.Errorf("%w: invalid payload: %w", ErrEnvelope, err)
	}

	env := Envelope{
		SchemaVersion: schemaVersion,
		Kind:          kind,
		Producer:      producer,
		CreatedAt:     createdAt,
		Provenance:    provenance,
		PayloadSHA256: payloadSHA,
		Payload:       payload,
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

// Package blobs implements content-addressed immutable blob storage and
// SHA-256 integrity-verified offline transfer envelopes.
package blobs

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

// ErrBlobCorruption is returned when stored blob bytes fail SHA-256 verification.
var ErrBlobCorruption = errors.New("blob integrity verification failed")

var sha256Re = regexp.MustCompile(`^[0-9a-f]{64}$`)

// SHA256Bytes returns the lowercase hexadecimal SHA-256 digest of data.
func SHA256Bytes(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

// SHA256Text returns the lowercase hexadecimal SHA-256 digest of UTF-8 text.
func SHA256Text(text string) string {
	return SHA256Bytes([]byte(text))
}

// SHA256File streams a file from disk and returns its lowercase hex SHA-256 digest.
func SHA256File(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer func() { _ = f.Close() }()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

// BlobMeta describes an immutable content-addressed object.
type BlobMeta struct {
	SHA256    string
	SizeBytes int
	MediaType string
	Path      string
	Created   bool
	CreatedAt string
}

// ContentAddressedBlobStore stores immutable blobs under objects/<sha[:2]>/<sha>.
type ContentAddressedBlobStore struct {
	root       string
	objectsDir string
	fsync      bool
}

// NewContentAddressedBlobStore initializes a filesystem CAS rooted at root.
func NewContentAddressedBlobStore(root string, fsync bool) (*ContentAddressedBlobStore, error) {
	absRoot, err := filepath.Abs(root)
	if err != nil {
		return nil, err
	}
	objectsDir := filepath.Join(absRoot, "objects")
	if err := os.MkdirAll(objectsDir, 0o755); err != nil {
		return nil, err
	}
	return &ContentAddressedBlobStore{
		root:       absRoot,
		objectsDir: objectsDir,
		fsync:      fsync,
	}, nil
}

// Root returns the absolute store root directory.
func (s *ContentAddressedBlobStore) Root() string {
	return s.root
}

func validateSHA256(digest string) (string, error) {
	cleaned := strings.ToLower(strings.TrimSpace(digest))
	if !sha256Re.MatchString(cleaned) {
		return "", fmt.Errorf("invalid sha256 digest: %q", digest)
	}
	return cleaned, nil
}

// PathFor returns the resolved filesystem path for a validated SHA-256 digest.
func (s *ContentAddressedBlobStore) PathFor(digest string) (string, error) {
	sha, err := validateSHA256(digest)
	if err != nil {
		return "", err
	}
	return filepath.Join(s.objectsDir, sha[:2], sha), nil
}

// fsyncDir performs a best-effort directory fsync on platforms that support it.
func fsyncDir(dir string) {
	f, err := os.Open(dir)
	if err != nil {
		return
	}
	_ = f.Sync()
	_ = f.Close()
}

// Exists reports whether a regular object file with digest is currently stored.
func (s *ContentAddressedBlobStore) Exists(digest string) (bool, error) {
	p, err := s.PathFor(digest)
	if err != nil {
		return false, err
	}
	info, statErr := os.Lstat(p)
	if statErr != nil {
		if errors.Is(statErr, os.ErrNotExist) {
			return false, nil
		}
		return false, statErr
	}
	return info.Mode().IsRegular(), nil
}

// Put stores data immutably by SHA-256.
// Existing regular objects are verified on the fast path; corrupted regular files
// are atomically healed and non-regular obstructions fail closed.
func (s *ContentAddressedBlobStore) Put(data []byte, mediaType string) (BlobMeta, error) {
	if mediaType == "" {
		mediaType = "application/octet-stream"
	}
	digest := SHA256Bytes(data)
	dest, err := s.PathFor(digest)
	if err != nil {
		return BlobMeta{}, err
	}
	now := time.Now().UTC().Format("2006-01-02T15:04:05.000Z")
	if info, statErr := os.Lstat(dest); statErr == nil {
		if !info.Mode().IsRegular() {
			return BlobMeta{}, fmt.Errorf(
				"%w: blob destination %q is obstructed by a non-regular entry",
				ErrBlobCorruption,
				digest,
			)
		}
		actual, hashErr := SHA256File(dest)
		if hashErr == nil && actual == digest {
			return BlobMeta{
				SHA256:    digest,
				SizeBytes: len(data),
				MediaType: mediaType,
				Path:      dest,
				Created:   false,
				CreatedAt: now,
			}, nil
		}
		if hashErr != nil && !errors.Is(hashErr, os.ErrNotExist) {
			return BlobMeta{}, hashErr
		}
	} else if !errors.Is(statErr, os.ErrNotExist) {
		return BlobMeta{}, statErr
	}

	parent := filepath.Dir(dest)
	if err := os.MkdirAll(parent, 0o755); err != nil {
		return BlobMeta{}, err
	}
	tmp, err := os.CreateTemp(parent, ".blob-*")
	if err != nil {
		return BlobMeta{}, err
	}
	tmpName := tmp.Name()
	tmpMoved := false
	defer func() {
		if !tmpMoved {
			_ = os.Remove(tmpName)
		}
	}()

	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return BlobMeta{}, err
	}
	if s.fsync {
		if err := tmp.Sync(); err != nil {
			_ = tmp.Close()
			return BlobMeta{}, err
		}
	}
	if err := tmp.Close(); err != nil {
		return BlobMeta{}, err
	}

	created := false
	if linkErr := os.Link(tmpName, dest); linkErr == nil {
		created = true
		if s.fsync {
			fsyncDir(parent)
		}
	} else if errors.Is(linkErr, os.ErrExist) {
		destInfo, lstatErr := os.Lstat(dest)
		if lstatErr != nil || !destInfo.Mode().IsRegular() {
			return BlobMeta{}, fmt.Errorf(
				"%w: blob destination %q is obstructed by a non-regular entry",
				ErrBlobCorruption,
				digest,
			)
		}
		actual, hashErr := SHA256File(dest)
		if hashErr != nil {
			return BlobMeta{}, hashErr
		}
		if actual == digest {
			created = false
		} else {
			if renameErr := os.Rename(tmpName, dest); renameErr != nil {
				return BlobMeta{}, renameErr
			}
			tmpMoved = true
			created = true
			if s.fsync {
				fsyncDir(parent)
			}
		}
	} else {
		return BlobMeta{}, linkErr
	}

	return BlobMeta{
		SHA256:    digest,
		SizeBytes: len(data),
		MediaType: mediaType,
		Path:      dest,
		Created:   created,
		CreatedAt: now,
	}, nil
}

// Get reads object bytes for digest, failing closed with ErrBlobCorruption when verify is true.
func (s *ContentAddressedBlobStore) Get(digest string, verify bool) ([]byte, error) {
	sha, err := validateSHA256(digest)
	if err != nil {
		return nil, err
	}
	target, err := s.PathFor(sha)
	if err != nil {
		return nil, err
	}
	info, statErr := os.Lstat(target)
	if statErr != nil {
		return nil, statErr
	}
	if !info.Mode().IsRegular() {
		return nil, fmt.Errorf("%w: blob %q is not a regular file", ErrBlobCorruption, sha)
	}
	data, err := os.ReadFile(target)
	if err != nil {
		return nil, err
	}
	if verify {
		actual := SHA256Bytes(data)
		if actual != sha {
			return nil, fmt.Errorf("%w: blob %q actual sha256=%s", ErrBlobCorruption, sha, actual)
		}
	}
	return data, nil
}

// ListHashes returns all stored SHA-256 digests in deterministic sorted order.
func (s *ContentAddressedBlobStore) ListHashes() ([]string, error) {
	shards, err := os.ReadDir(s.objectsDir)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return nil, nil
		}
		return nil, err
	}
	var digests []string
	for _, shard := range shards {
		if !shard.IsDir() || len(shard.Name()) != 2 {
			continue
		}
		shardDir := filepath.Join(s.objectsDir, shard.Name())
		entries, readErr := os.ReadDir(shardDir)
		if readErr != nil {
			return nil, readErr
		}
		for _, entry := range entries {
			name := entry.Name()
			if !sha256Re.MatchString(name) || !strings.HasPrefix(name, shard.Name()) {
				continue
			}
			isReg := entry.Type().IsRegular()
			if entry.Type() == 0 {
				info, lstatErr := os.Lstat(filepath.Join(shardDir, name))
				if lstatErr != nil {
					continue
				}
				isReg = info.Mode().IsRegular()
			}
			if isReg {
				digests = append(digests, name)
			}
		}
	}
	slices.Sort(digests)
	return digests, nil
}

// VerifyAll verifies every stored blob on disk and returns any corrupted digests.
func (s *ContentAddressedBlobStore) VerifyAll() ([]string, error) {
	digests, err := s.ListHashes()
	if err != nil {
		return nil, err
	}
	var corrupted []string
	for _, digest := range digests {
		target, err := s.PathFor(digest)
		if err != nil {
			return nil, err
		}
		actual, err := SHA256File(target)
		if err != nil {
			return nil, err
		}
		if actual != digest {
			corrupted = append(corrupted, digest)
		}
	}
	return corrupted, nil
}

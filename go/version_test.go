package norma

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestVersionMatchesRepoRoot(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "VERSION"))
	if err != nil {
		t.Fatalf("read root VERSION: %v", err)
	}
	want := strings.TrimSpace(string(raw))
	if Version != want {
		t.Fatalf("go Version=%q does not match root VERSION=%q", Version, want)
	}
}

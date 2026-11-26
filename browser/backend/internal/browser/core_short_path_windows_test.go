//go:build windows

package browser

import (
	"os"
	"path/filepath"
	"testing"
)

func TestPreferShortCoreExecutablePathRemainsUsable(t *testing.T) {
	root := filepath.Join(t.TempDir(), "portable browser with spaces", "chrome core with a long name")
	exePath := filepath.Join(root, "chrome.exe")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatalf("create test directory: %v", err)
	}
	if err := os.WriteFile(exePath, []byte("stub"), 0o755); err != nil {
		t.Fatalf("write test executable: %v", err)
	}

	resolved := preferShortCoreExecutablePath(exePath)
	if _, err := os.Stat(resolved); err != nil {
		t.Fatalf("resolved short path is not usable: %q: %v", resolved, err)
	}
	if len(resolved) > len(exePath) {
		t.Fatalf("resolved path became longer: %d > %d", len(resolved), len(exePath))
	}
}

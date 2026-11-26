package browser

import (
	"ant-chrome/backend/internal/config"
	"os"
	"path/filepath"
	"testing"
)

func writeFallbackTestCore(t *testing.T, root string, name string) string {
	t.Helper()
	coreDir := filepath.Join(root, "chrome", name)
	exePath := filepath.Join(coreDir, filepath.FromSlash(CoreExecutableCandidates()[0]))
	if err := os.MkdirAll(filepath.Dir(exePath), 0o755); err != nil {
		t.Fatalf("create test core directory: %v", err)
	}
	if err := os.WriteFile(exePath, []byte("stub"), 0o755); err != nil {
		t.Fatalf("write test core executable: %v", err)
	}
	return coreDir
}

func TestResolveChromeBinaryFallsBackFromMissingSelectedCore(t *testing.T) {
	root := t.TempDir()
	validCoreDir := writeFallbackTestCore(t, root, "stable-144")
	cfg := config.DefaultConfig()
	cfg.Browser.Cores = []Core{
		{CoreId: "broken-148", CoreName: "Broken 148", CorePath: filepath.Join(root, "missing-148"), IsDefault: true},
		{CoreId: "stable-144", CoreName: "Stable 144", CorePath: validCoreDir},
	}
	manager := NewManager(cfg, root)

	exePath, err := manager.ResolveChromeBinary(&Profile{CoreId: "broken-148"})
	if err != nil {
		t.Fatalf("ResolveChromeBinary returned error: %v", err)
	}
	wantPath := filepath.Join(validCoreDir, filepath.FromSlash(CoreExecutableCandidates()[0]))
	gotInfo, gotErr := os.Stat(exePath)
	wantInfo, wantErr := os.Stat(wantPath)
	if gotErr != nil || wantErr != nil || !os.SameFile(gotInfo, wantInfo) {
		t.Fatalf("fallback executable = %q, want same file as %q", exePath, wantPath)
	}
}

func TestApplyDefaultsMigratesProfileFromMissingCore(t *testing.T) {
	root := t.TempDir()
	validCoreDir := writeFallbackTestCore(t, root, "stable-144")
	cfg := config.DefaultConfig()
	cfg.Browser.Cores = []Core{
		{CoreId: "broken-148", CoreName: "Broken 148", CorePath: filepath.Join(root, "missing-148"), IsDefault: true},
		{CoreId: "stable-144", CoreName: "Stable 144", CorePath: validCoreDir},
	}
	manager := NewManager(cfg, root)
	profile := &Profile{ProfileId: "profile-1", CoreId: "broken-148"}

	if changed := manager.ApplyDefaults(profile); !changed {
		t.Fatal("ApplyDefaults should report a migrated core")
	}
	if profile.CoreId != "stable-144" {
		t.Fatalf("profile core = %q, want stable-144", profile.CoreId)
	}
}

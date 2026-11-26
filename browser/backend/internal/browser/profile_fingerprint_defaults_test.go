package browser

import (
	"strings"
	"testing"
)

func TestUpgradeLegacyMinimalFingerprintArgsAddsEffectiveRuntimeArgs(t *testing.T) {
	args := upgradeLegacyMinimalFingerprintArgs([]string{"--fingerprint-brand=Chrome", "--fingerprint-platform=windows"})

	assertStringSliceContains(t, args, "--disable-non-proxied-udp")
	assertStringSliceContains(t, args, "--webrtc-ip-handling-policy=disable_non_proxied_udp")
	assertStringSliceContains(t, args, "--disable-quic")
	assertStringSliceContains(t, args, "--proxy-bypass-list=<-loopback>")
	assertStringSliceContains(t, args, "--window-size=1280,800")

	// 确认不再强制写死噪声为 0
	for _, arg := range args {
		if arg == "--fingerprinting-canvas-image-data-noise=0" || arg == "--fingerprinting-client-rects-noise=0" {
			t.Fatalf("unexpected noise=0 flag found in upgraded args: %s", arg)
		}
	}
}

func TestResolveDefaultWindowSizeDispersion(t *testing.T) {
	size1 := ResolveDefaultWindowSize("profile_1")
	size2 := ResolveDefaultWindowSize("profile_2")
	if size1 == "" || size2 == "" {
		t.Fatalf("resolved window size should not be empty")
	}
}

func TestEnsureRuntimeFingerprintArgsRespectsExplicitNoiseEnablement(t *testing.T) {
	args := EnsureRuntimeFingerprintArgs([]string{
		"--fingerprint-brand=Chrome",
		"--fingerprint-platform=windows",
		"--fingerprinting-canvas-image-data-noise",
		"--fingerprinting-client-rects-noise",
	})
	assertStringSliceContains(t, args, "--fingerprinting-canvas-image-data-noise")
	assertStringSliceContains(t, args, "--fingerprinting-client-rects-noise")
	if got := countFingerprintArgKey(args, "--fingerprinting-canvas-image-data-noise"); got != 1 {
		t.Fatalf("canvas noise flag count = %d, want 1: %#v", got, args)
	}
	if got := countFingerprintArgKey(args, "--fingerprinting-client-rects-noise"); got != 1 {
		t.Fatalf("client rects noise flag count = %d, want 1: %#v", got, args)
	}
}

func countFingerprintArgKey(args []string, key string) int {
	count := 0
	for _, arg := range args {
		if arg == key || strings.HasPrefix(arg, key+"=") {
			count++
		}
	}
	return count
}

func TestUpgradeLegacyMinimalFingerprintArgsKeepsCustomArgs(t *testing.T) {
	args := upgradeLegacyMinimalFingerprintArgs([]string{"--fingerprint=123", "--fingerprint-brand=Chrome"})

	if got, want := len(args), 2; got != want {
		t.Fatalf("fingerprint args length = %d, want %d: %#v", got, want, args)
	}
	assertStringSliceContains(t, args, "--fingerprint=123")
	assertStringSliceContains(t, args, "--fingerprint-brand=Chrome")
}

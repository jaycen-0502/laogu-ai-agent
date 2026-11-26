package proxy

import (
	"ant-chrome/backend/internal/config"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const testVlessRealityURI = "vless://00000000-0000-0000-0000-000000000301@edge.example.com:443?encryption=none&flow=xtls-rprx-vision&security=reality&sni=cover.example.com&fp=chrome&pbk=EJtkk-Tet3KsoAmz9ixLfN0yxj23SkrdWsk3w5y77lw&sid=a1b2c3&spx=%2F&type=tcp#Reality%20Node"

func TestVlessRealityURIKeepsRealitySettings(t *testing.T) {
	_, outbound, err := ParseProxyNode(testVlessRealityURI)
	if err != nil {
		t.Fatal(err)
	}
	stream := outbound["streamSettings"].(map[string]interface{})
	if stream["security"] != "reality" {
		t.Fatalf("security = %v, want reality", stream["security"])
	}
	if _, exists := stream["tlsSettings"]; exists {
		t.Fatalf("REALITY URI must not be emitted as TLS: %#v", stream)
	}
	reality := stream["realitySettings"].(map[string]interface{})
	for key, want := range map[string]interface{}{
		"serverName":  "cover.example.com",
		"fingerprint": "chrome",
		"publicKey":   "EJtkk-Tet3KsoAmz9ixLfN0yxj23SkrdWsk3w5y77lw",
		"shortId":     "a1b2c3",
		"spiderX":     "/",
	} {
		if reality[key] != want {
			t.Fatalf("realitySettings.%s = %v, want %v", key, reality[key], want)
		}
	}
}

func TestVlessRealityURIRejectsMissingPublicKey(t *testing.T) {
	uri := "vless://00000000-0000-0000-0000-000000000302@edge.example.com:443?security=reality&sni=cover.example.com&type=tcp"
	_, _, err := ParseProxyNode(uri)
	if err == nil || !strings.Contains(err.Error(), "public-key") {
		t.Fatalf("error = %v, want actionable public-key error", err)
	}
}

func TestVlessRealityURIGeneratedConfigPassesBundledXrayPreflight(t *testing.T) {
	binaryPath, err := filepath.Abs(filepath.Join("..", "..", "..", "bin", "xray.exe"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(binaryPath); err != nil {
		t.Skip("bundled Xray not available")
	}
	_, outbound, err := ParseProxyNode(testVlessRealityURI)
	if err != nil {
		t.Fatal(err)
	}
	cfg := &config.Config{}
	cfg.Browser.XrayBinaryPath = binaryPath
	cfg.Browser.UserDataRoot = t.TempDir()
	manager := NewXrayManager(cfg, filepath.Dir(binaryPath))
	t.Cleanup(manager.StopAll)
	port, err := nextAvailablePort()
	if err != nil {
		t.Fatal(err)
	}
	cfgPath, err := manager.buildRuntimeConfig("reality-uri-preflight", outbound, port, "")
	if err != nil {
		t.Fatal(err)
	}
	stderrPath := filepath.Join(filepath.Dir(cfgPath), "xray-preflight-stderr.log")
	if err = manager.testRuntimeConfig(binaryPath, cfgPath, stderrPath); err != nil {
		t.Fatalf("bundled Xray rejected REALITY URI config: %v", err)
	}
}

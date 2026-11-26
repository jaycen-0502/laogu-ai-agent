package proxy

import (
	"ant-chrome/backend/internal/config"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const realityTestPublicKey = "EJtkk-Tet3KsoAmz9ixLfN0yxj23SkrdWsk3w5y77lw"

func TestClashVlessRealityRecoversMisindentedFields(t *testing.T) {
	src := `
name: reality-flat
type: vless
server: edge.example.com
port: 443
uuid: 00000000-0000-0000-0000-000000000101
tls: true
network: tcp
flow: xtls-rprx-vision
servername: sni.example.com
reality-opts:
public-key: ` + realityTestPublicKey + `
short-id: a1b2c3
client-fingerprint: chrome
`

	_, outbound, err := ParseProxyNode(src)
	if err != nil {
		t.Fatalf("ParseProxyNode returned error: %v", err)
	}
	reality := realitySettingsFromOutbound(t, outbound)
	if reality["publicKey"] != realityTestPublicKey {
		t.Fatalf("publicKey = %v, want flattened field to be recovered", reality["publicKey"])
	}
	if reality["shortId"] != "a1b2c3" {
		t.Fatalf("shortId = %v, want flattened field to be recovered", reality["shortId"])
	}
}

func TestClashVlessRealityAcceptsFieldAliases(t *testing.T) {
	src := `
name: reality-aliases
type: vless
server: edge.example.com
port: 443
uuid: 00000000-0000-0000-0000-000000000102
network: tcp
flow: xtls-rprx-vision
servername: sni.example.com
reality-opts:
  publicKey: ` + realityTestPublicKey + `
  shortId: d4e5f6
client-fingerprint: chrome
`

	_, outbound, err := ParseProxyNode(src)
	if err != nil {
		t.Fatalf("ParseProxyNode returned error: %v", err)
	}
	reality := realitySettingsFromOutbound(t, outbound)
	if reality["publicKey"] != realityTestPublicKey || reality["shortId"] != "d4e5f6" {
		t.Fatalf("aliases were not normalized: %#v", reality)
	}
}

func TestClashVlessRealityRejectsMissingPublicKey(t *testing.T) {
	src := `
name: reality-missing-key
type: vless
server: edge.example.com
port: 443
uuid: 00000000-0000-0000-0000-000000000103
network: tcp
servername: sni.example.com
reality-opts:
  short-id: a1b2c3
`

	_, _, err := ParseProxyNode(src)
	if err == nil {
		t.Fatal("expected incomplete REALITY config to fail during import validation")
	}
	if !strings.Contains(err.Error(), "public-key") || !strings.Contains(err.Error(), "reality-opts") {
		t.Fatalf("error should explain how to fix the YAML indentation: %v", err)
	}
}

func TestValidateProxyConfigRejectsIncompleteReality(t *testing.T) {
	src := `
name: reality-invalid
type: vless
server: edge.example.com
port: 443
uuid: 00000000-0000-0000-0000-000000000104
network: tcp
servername: sni.example.com
reality-opts: {}
`

	ok, msg := ValidateProxyConfig(src, nil, "")
	if ok {
		t.Fatal("expected incomplete REALITY config to fail validation")
	}
	if !strings.Contains(msg, "public-key") {
		t.Fatalf("unexpected validation message: %s", msg)
	}
}

func TestClashVlessRealityGeneratedConfigPassesBundledXrayPreflight(t *testing.T) {
	binaryPath, err := filepath.Abs(filepath.Join("..", "..", "..", "bin", "xray.exe"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(binaryPath); err != nil {
		t.Skip("bundled Xray not available")
	}

	src := `
name: reality-preflight
type: vless
server: edge.example.com
port: 443
uuid: 00000000-0000-0000-0000-000000000105
tls: true
network: tcp
flow: xtls-rprx-vision
servername: sni.example.com
reality-opts:
  public-key: ` + realityTestPublicKey + `
  short-id: a1b2c3
client-fingerprint: chrome
`
	_, outbound, err := ParseProxyNode(src)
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
	cfgPath, err := manager.buildRuntimeConfig("reality-yaml-preflight", outbound, port, "")
	if err != nil {
		t.Fatal(err)
	}
	stderrPath := filepath.Join(filepath.Dir(cfgPath), "xray-preflight-stderr.log")
	if err = manager.testRuntimeConfig(binaryPath, cfgPath, stderrPath); err != nil {
		t.Fatalf("bundled Xray rejected normalized REALITY config: %v", err)
	}
}

func realitySettingsFromOutbound(t *testing.T, outbound map[string]interface{}) map[string]interface{} {
	t.Helper()
	stream, ok := outbound["streamSettings"].(map[string]interface{})
	if !ok {
		t.Fatalf("streamSettings missing: %#v", outbound)
	}
	if stream["security"] != "reality" || stream["network"] != "tcp" {
		t.Fatalf("unexpected REALITY stream settings: %#v", stream)
	}
	reality, ok := stream["realitySettings"].(map[string]interface{})
	if !ok {
		t.Fatalf("realitySettings missing: %#v", stream)
	}
	return reality
}

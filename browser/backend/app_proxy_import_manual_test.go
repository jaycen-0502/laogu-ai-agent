package backend

import (
	"strings"
	"testing"
)

const manualVlessRealityURI = "vless://00000000-0000-0000-0000-000000000401@edge.example.com:443?encryption=none&flow=xtls-rprx-vision&security=reality&sni=cover.example.com&fp=chrome&pbk=EJtkk-Tet3KsoAmz9ixLfN0yxj23SkrdWsk3w5y77lw&sid=a1b2c3&type=tcp#Reality%20One"

func TestBrowserProxyNormalizeImportTextConvertsVlessRealityURI(t *testing.T) {
	result, err := (&App{}).BrowserProxyNormalizeImportText(manualVlessRealityURI)
	if err != nil {
		t.Fatal(err)
	}
	if result["detectedType"] != "uri" || result["proxyCount"] != 1 {
		t.Fatalf("result = %#v", result)
	}
	content, _ := result["content"].(string)
	for _, expected := range []string{"type: vless", "reality-opts:", "public-key:", "short-id:"} {
		if !strings.Contains(content, expected) {
			t.Fatalf("converted YAML missing %q:\n%s", expected, content)
		}
	}
}

func TestBrowserProxyNormalizeImportTextConvertsMultipleURIs(t *testing.T) {
	input := manualVlessRealityURI + "\n" + strings.Replace(manualVlessRealityURI, "Reality%20One", "Reality%20Two", 1)
	result, err := (&App{}).BrowserProxyNormalizeImportText(input)
	if err != nil {
		t.Fatal(err)
	}
	if result["proxyCount"] != 2 {
		t.Fatalf("proxyCount = %v, want 2", result["proxyCount"])
	}
}

func TestBrowserProxyNormalizeImportTextKeepsYAML(t *testing.T) {
	raw := "proxies:\n  - name: existing\n    type: socks5\n    server: 127.0.0.1\n    port: 1080"
	result, err := (&App{}).BrowserProxyNormalizeImportText(raw)
	if err != nil {
		t.Fatal(err)
	}
	if result["detectedType"] != "yaml" || result["content"] != raw {
		t.Fatalf("result = %#v", result)
	}
}

func TestBrowserProxyNormalizeImportTextReportsBadLine(t *testing.T) {
	_, err := (&App{}).BrowserProxyNormalizeImportText(manualVlessRealityURI + "\nnot-a-proxy")
	if err == nil || !strings.Contains(err.Error(), "第 2 行") {
		t.Fatalf("error = %v, want line number", err)
	}
}

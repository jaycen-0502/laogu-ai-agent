package proxy

import (
	"ant-chrome/backend/internal/config"
	"encoding/json"
	"os"
	"testing"
)

func TestXrayRuntimeUsesBuiltInDNSForProxyServerDomain(t *testing.T) {
	cfg := &config.Config{}
	cfg.Browser.UserDataRoot = t.TempDir()
	manager := &XrayManager{Config: cfg, AppRoot: t.TempDir()}
	outbound := map[string]interface{}{
		"protocol": "vless",
		"tag":      "proxy-out",
		"settings": map[string]interface{}{
			"vnext": []interface{}{
				map[string]interface{}{
					"address": "rotating-node.example.com",
					"port":    443,
					"users": []interface{}{
						map[string]interface{}{"id": "00000000-0000-0000-0000-000000000201", "encryption": "none"},
					},
				},
			},
		},
		"streamSettings": map[string]interface{}{"network": "tcp"},
	}

	path, err := manager.buildRuntimeConfig("dns-refresh-domain", outbound, 21080, "")
	if err != nil {
		t.Fatal(err)
	}
	runtimeConfig := readXrayRuntimeConfig(t, path)
	outbounds := runtimeConfig["outbounds"].([]interface{})
	proxyOutbound := outbounds[0].(map[string]interface{})
	stream := proxyOutbound["streamSettings"].(map[string]interface{})
	if sockopt, ok := stream["sockopt"].(map[string]interface{}); ok {
		if sockopt["domainStrategy"] == "UseIP" {
			t.Fatalf("proxy server domain must not be forced to UseIP: %#v", sockopt)
		}
	}
}

func TestXrayRuntimeLeavesLiteralProxyIPUnchanged(t *testing.T) {
	outbound := map[string]interface{}{
		"protocol": "vless",
		"settings": map[string]interface{}{
			"vnext": []interface{}{map[string]interface{}{"address": "192.0.2.10", "port": 443}},
		},
		"streamSettings": map[string]interface{}{"network": "tcp"},
	}
	sanitizeXrayOutbounds([]interface{}{outbound})
	stream := outbound["streamSettings"].(map[string]interface{})
	if _, exists := stream["sockopt"]; exists {
		t.Fatalf("literal proxy IP does not need DNS strategy: %#v", stream)
	}
}

func TestXrayRuntimePreservesExplicitProxyDNSStrategy(t *testing.T) {
	outbound := map[string]interface{}{
		"protocol": "vless",
		"settings": map[string]interface{}{
			"vnext": []interface{}{map[string]interface{}{"address": "node.example.com", "port": 443}},
		},
		"streamSettings": map[string]interface{}{
			"network": "tcp",
			"sockopt": map[string]interface{}{"domainStrategy": "UseIPv4"},
		},
	}
	sanitizeXrayOutbounds([]interface{}{outbound})
	stream := outbound["streamSettings"].(map[string]interface{})
	sockopt := stream["sockopt"].(map[string]interface{})
	if sockopt["domainStrategy"] != "UseIPv4" {
		t.Fatalf("explicit domainStrategy was overwritten: %#v", sockopt)
	}
}

func TestXrayDNSConfigRefreshesExpiredRecords(t *testing.T) {
	for name, dnsConfig := range map[string]map[string]interface{}{
		"default":     defaultXrayDNSConfig(),
		"custom_list": parseDnsConfig("1.1.1.1,8.8.8.8"),
		"custom_yaml": parseDnsConfig("dns:\n  enable: true\n  nameserver:\n    - 1.1.1.1\n  fallback:\n    - 8.8.8.8"),
	} {
		t.Run(name, func(t *testing.T) {
			if dnsConfig["queryStrategy"] != "UseIP" {
				t.Fatalf("queryStrategy = %v, want UseIP", dnsConfig["queryStrategy"])
			}
			if dnsConfig["disableCache"] != false {
				t.Fatalf("disableCache = %v, want false", dnsConfig["disableCache"])
			}
			if dnsConfig["serveStale"] != false {
				t.Fatalf("serveStale = %v, want false", dnsConfig["serveStale"])
			}
		})
	}
}

func TestDefaultXrayDNSConfigUsesOverseasResolversOnly(t *testing.T) {
	dnsCfg := defaultXrayDNSConfig()
	servers, ok := dnsCfg["servers"].([]interface{})
	if !ok {
		t.Fatalf("expected servers slice, got %T", dnsCfg["servers"])
	}
	want := []string{"8.8.8.8", "8.8.4.4", "1.1.1.1", "1.0.0.1"}
	if len(servers) != len(want) {
		t.Fatalf("servers length = %d, want %d: %#v", len(servers), len(want), servers)
	}
	for i, expected := range want {
		if servers[i] != expected {
			t.Fatalf("server[%d] = %v, want %s", i, servers[i], expected)
		}
	}
}

func readXrayRuntimeConfig(t *testing.T, path string) map[string]interface{} {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var runtimeConfig map[string]interface{}
	if err = json.Unmarshal(data, &runtimeConfig); err != nil {
		t.Fatal(err)
	}
	return runtimeConfig
}

func TestXrayAndSingBoxDNSAvoidMainlandAndDirectLeaks(t *testing.T) {
	cfg := &config.Config{}
	cfg.Browser.UserDataRoot = t.TempDir()
	manager := &XrayManager{Config: cfg, AppRoot: t.TempDir()}
	outbound := map[string]interface{}{
		"protocol": "vless",
		"tag":      "proxy-out",
		"settings": map[string]interface{}{
			"vnext": []interface{}{map[string]interface{}{"address": "198.51.100.1", "port": 443}},
		},
	}
	path, err := manager.buildRuntimeConfig("dns-route-check", outbound, 21081, "")
	if err != nil {
		t.Fatal(err)
	}
	rt := readXrayRuntimeConfig(t, path)
	dnsMap := rt["dns"].(map[string]interface{})
	if dnsMap["tag"] != "dns-internal" {
		t.Fatalf("expected dns.tag=dns-internal, got %#v", dnsMap["tag"])
	}
	routing := rt["routing"].(map[string]interface{})
	if routing["domainStrategy"] != "AsIs" {
		t.Fatalf("expected domainStrategy=AsIs, got %#v", routing["domainStrategy"])
	}

	sbDNS := defaultSingBoxDNSConfig()
	sbServers := sbDNS["servers"].([]interface{})
	for _, s := range sbServers {
		srv := s.(map[string]interface{})
		if srv["server"] == "223.5.5.5" || srv["detour"] == "direct" {
			t.Fatalf("unexpected mainland or direct DNS leak in sing-box config: %#v", srv)
		}
	}
}

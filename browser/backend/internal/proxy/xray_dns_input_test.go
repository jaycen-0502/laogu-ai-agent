package proxy

import (
	"reflect"
	"strings"
	"testing"
)

func TestNormalizeXrayDNSInputAcceptsCommonSeparatorsAndDeduplicates(t *testing.T) {
	canonical, servers, err := NormalizeXrayDNSInput("223.5.5.5\n119.29.29.29，1.1.1.1; 8.8.8.8  223.5.5.5")
	if err != nil {
		t.Fatal(err)
	}
	want := []string{"223.5.5.5", "119.29.29.29", "1.1.1.1", "8.8.8.8"}
	if !reflect.DeepEqual(servers, want) {
		t.Fatalf("servers = %#v, want %#v", servers, want)
	}
	if canonical != strings.Join(want, "\n") {
		t.Fatalf("canonical = %q", canonical)
	}
}

func TestNormalizeXrayDNSInputAcceptsDoHIPPortAndIPv6(t *testing.T) {
	_, servers, err := NormalizeXrayDNSInput("https://1.1.1.1/dns-query\n8.8.8.8:53\n[2001:4860:4860::8888]:53\n2606:4700:4700::1111")
	if err != nil {
		t.Fatal(err)
	}
	if len(servers) != 4 {
		t.Fatalf("servers = %#v", servers)
	}
}

func TestNormalizeXrayDNSInputKeepsClashYAMLCompatible(t *testing.T) {
	canonical, servers, err := NormalizeXrayDNSInput("dns:\n  enable: true\n  nameserver:\n    - 223.5.5.5\n  fallback:\n    - https://1.1.1.1/dns-query")
	if err != nil {
		t.Fatal(err)
	}
	if len(servers) != 2 || !strings.Contains(canonical, "dns:") {
		t.Fatalf("canonical = %q, servers = %#v", canonical, servers)
	}
}

func TestNormalizeXrayDNSInputReportsInvalidEntry(t *testing.T) {
	for _, raw := range []string{"1.1.1.999", "tls://1.1.1.1:853", "not a dns server"} {
		t.Run(raw, func(t *testing.T) {
			_, _, err := NormalizeXrayDNSInput(raw)
			if err == nil || !strings.Contains(err.Error(), raw) {
				t.Fatalf("error = %v, want invalid entry in message", err)
			}
		})
	}
}

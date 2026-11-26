package proxy

import (
	"ant-chrome/backend/internal/config"
	"crypto/tls"
	"encoding/binary"
	"encoding/json"
	"fmt"
	xproxy "golang.org/x/net/proxy"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"testing"
	"time"
)

func TestXrayBrowserPreservesSOCKSTargetWithDifferentSNI(t *testing.T) {
	for _, tc := range []struct {
		name, sni, want string
		routeOnly       bool
	}{
		{"matching_sni", "origin.audit.invalid", "origin.audit.invalid", false},
		{"different_sni_default", "cover.audit.invalid", "origin.audit.invalid", false},
		{"different_sni_route_only", "cover.audit.invalid", "origin.audit.invalid", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			upstream, err := net.Listen("tcp", "127.0.0.1:0")
			if err != nil {
				t.Fatal(err)
			}
			defer upstream.Close()
			captured := make(chan string, 1)
			go func() {
				conn, e := upstream.Accept()
				if e != nil {
					return
				}
				defer conn.Close()
				_ = conn.SetDeadline(time.Now().Add(5 * time.Second))
				head := make([]byte, 2)
				if _, e = io.ReadFull(conn, head); e != nil {
					return
				}
				methods := make([]byte, int(head[1]))
				if _, e = io.ReadFull(conn, methods); e != nil {
					return
				}
				if _, e = conn.Write([]byte{5, 0}); e != nil {
					return
				}
				req := make([]byte, 4)
				if _, e = io.ReadFull(conn, req); e != nil {
					return
				}
				var host string
				switch req[3] {
				case 3:
					n := make([]byte, 1)
					if _, e = io.ReadFull(conn, n); e != nil {
						return
					}
					b := make([]byte, int(n[0]))
					if _, e = io.ReadFull(conn, b); e != nil {
						return
					}
					host = string(b)
				case 1:
					b := make([]byte, 4)
					if _, e = io.ReadFull(conn, b); e != nil {
						return
					}
					host = net.IP(b).String()
				default:
					return
				}
				p := make([]byte, 2)
				if _, e = io.ReadFull(conn, p); e != nil {
					return
				}
				captured <- fmt.Sprintf("%s:%d", host, binary.BigEndian.Uint16(p))
				_, _ = conn.Write([]byte{5, 0, 0, 1, 127, 0, 0, 1, 0, 0})
			}()
			root, err := filepath.Abs("../../..")
			if err != nil {
				t.Fatal(err)
			}
			if _, err := os.Stat(filepath.Join(root, "bin", "xray.exe")); err != nil {
				t.Skip("bundled Xray not available")
			}
			cfg := &config.Config{}
			cfg.Browser.UserDataRoot = t.TempDir()
			m := &XrayManager{Config: cfg, AppRoot: root}
			port, err := nextAvailablePort()
			if err != nil {
				t.Fatal(err)
			}
			outbound := map[string]interface{}{"protocol": "socks", "tag": "proxy-out", "settings": map[string]interface{}{"servers": []interface{}{map[string]interface{}{"address": "127.0.0.1", "port": upstream.Addr().(*net.TCPAddr).Port}}}}
			path, err := m.buildRuntimeConfig(tc.name, outbound, port, "")
			if err != nil {
				t.Fatal(err)
			}
			if tc.routeOnly {
				b, err := os.ReadFile(path)
				if err != nil {
					t.Fatal(err)
				}
				var obj map[string]interface{}
				if err = json.Unmarshal(b, &obj); err != nil {
					t.Fatal(err)
				}
				inbound := obj["inbounds"].([]interface{})[0].(map[string]interface{})
				inbound["sniffing"].(map[string]interface{})["routeOnly"] = true
				b, err = json.Marshal(obj)
				if err != nil {
					t.Fatal(err)
				}
				if err = os.WriteFile(path, b, 0600); err != nil {
					t.Fatal(err)
				}
			}
			cmd := exec.Command(filepath.Join(root, "bin", "xray.exe"), "run", "-c", path)
			hideWindow(cmd)
			if err = cmd.Start(); err != nil {
				t.Fatal(err)
			}
			defer func() { _ = cmd.Process.Kill(); _ = cmd.Wait() }()
			if err = waitSocks5Ready("127.0.0.1", port, 5*time.Second); err != nil {
				t.Fatal(err)
			}
			dialer, err := xproxy.SOCKS5("tcp", net.JoinHostPort("127.0.0.1", strconv.Itoa(port)), nil, &net.Dialer{Timeout: 3 * time.Second})
			if err != nil {
				t.Fatal(err)
			}
			conn, err := dialer.Dial("tcp", "origin.audit.invalid:443")
			if err != nil {
				t.Fatal(err)
			}
			defer conn.Close()
			_ = conn.SetDeadline(time.Now().Add(3 * time.Second))
			tlsConn := tls.Client(conn, &tls.Config{ServerName: tc.sni, InsecureSkipVerify: true})
			_ = tlsConn.Handshake()
			select {
			case target := <-captured:
				if target != tc.want+":443" {
					t.Fatalf("got %s, expected %s", target, tc.want)
				}
				t.Logf("SOCKS requested origin.audit.invalid:443; TLS SNI=%s; routeOnly=%t; upstream received %s", tc.sni, tc.routeOnly, target)
			case <-time.After(time.Second):
				t.Fatal("upstream request not captured")
			}
		})
	}
}

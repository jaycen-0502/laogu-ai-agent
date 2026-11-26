package proxy

import (
	"ant-chrome/backend/internal/logger"
	"bytes"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"
)

func TestXrayRecoveryRestoresHTTPThroughOriginalPort(t *testing.T) {
	m, _ := stabilityTestManager(t)
	payload := bytes.Repeat([]byte("stable-page-content\n"), 4096)
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { _, _ = w.Write(payload) }))
	defer origin.Close()
	recovered := make(chan struct{}, 1)
	m.OnBridgeRecovered = func(string) { recovered <- struct{}{} }
	binary, err := m.resolveBinary()
	if err != nil {
		t.Fatal(err)
	}
	key := "http-recovery-test"
	outbounds := []interface{}{map[string]interface{}{"protocol": "direct", "tag": "proxy-out"}}
	routes := []interface{}{map[string]interface{}{"type": "field", "inboundTag": []string{"socks-in"}, "outboundTag": "proxy-out"}}
	original, old, err := m.launchBridgeAttempt(logger.New("XrayTest"), key, binary, outbounds, routes, 0, "", true, 1)
	if err != nil {
		t.Fatal(err)
	}
	client, err := buildSocks5HTTPClient(strings.TrimPrefix(original, "socks5://"), 5*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer client.CloseIdleConnections()
	fetch := func() error {
		req, err := http.NewRequest(http.MethodGet, origin.URL, nil)
		if err != nil {
			return err
		}
		req.Close = true
		resp, err := client.Do(req)
		if err != nil {
			return err
		}
		defer resp.Body.Close()
		data, err := io.ReadAll(resp.Body)
		if err != nil {
			return err
		}
		if resp.StatusCode != 200 || !bytes.Equal(data, payload) {
			return fmt.Errorf("incomplete page: status %d, bytes %d", resp.StatusCode, len(data))
		}
		return nil
	}
	if err = fetch(); err != nil {
		t.Fatal(err)
	}
	if err = old.Cmd.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	select {
	case <-recovered:
	case <-time.After(5 * time.Second):
		t.Fatal("bridge did not recover")
	}
	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if err := fetch(); err != nil {
				t.Errorf("page after recovery: %v", err)
			}
		}()
	}
	wg.Wait()
	m.mu.Lock()
	next := m.Bridges[key]
	kept := next != old && next.Port == old.Port
	m.mu.Unlock()
	if !kept {
		t.Fatal("original browser endpoint changed")
	}
}

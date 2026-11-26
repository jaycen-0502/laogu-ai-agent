package proxy

import (
	"ant-chrome/backend/internal/config"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"testing"
	"time"
)

func stabilityTestManager(t *testing.T) (*XrayManager, string) {
	t.Helper()
	binary := os.Getenv("XRAY_TEST_BINARY")
	if binary == "" {
		binary, _ = filepath.Abs(filepath.Join("..", "..", "..", "bin", "xray.exe"))
	}
	if _, err := os.Stat(binary); err != nil {
		t.Skip("Xray binary not available; set XRAY_TEST_BINARY for integration tests")
	}
	cfg := &config.Config{}
	cfg.Browser.XrayBinaryPath = binary
	cfg.Browser.UserDataRoot = t.TempDir()
	cfg.ProxyCheck.BridgeStartTimeoutMs = 1500
	m := NewXrayManager(cfg, filepath.Dir(binary))
	t.Cleanup(func() {
		m.mu.Lock()
		live := make([]*XrayBridge, 0, len(m.Bridges))
		for _, b := range m.Bridges {
			live = append(live, b)
		}
		m.mu.Unlock()
		m.StopAll()
		for _, b := range live {
			if b.ExitDone != nil {
				select {
				case <-b.ExitDone:
				case <-time.After(3 * time.Second):
					t.Error("test process did not exit")
				}
			}
		}
	})
	// No connection is made to this dummy upstream by listener-health checks.
	return m, "socks5://test:dummy@127.0.0.1:9"
}

func awaitStability(t *testing.T, timeout time.Duration, check func() bool) {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		if check() {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatal("timed out waiting for expected bridge state")
}

func TestXrayRecoveryKeepsPortAndReferencesDuringConcurrentProbes(t *testing.T) {
	m, src := stabilityTestManager(t)
	recovered := make(chan string, 5)
	m.OnBridgeRecovered = func(key string) { recovered <- key }
	original, key, err := m.AcquireBridge(src, nil, "")
	if err != nil {
		t.Fatal(err)
	}
	if _, _, err = m.AcquireBridge(src, nil, ""); err != nil {
		t.Fatal(err)
	}
	for cycle := 0; cycle < 3; cycle++ {
		m.mu.Lock()
		old := m.Bridges[key]
		m.mu.Unlock()
		if err = old.Cmd.Process.Kill(); err != nil {
			t.Fatal(err)
		}
		var wg sync.WaitGroup
		for i := 0; i < 8; i++ {
			wg.Add(1)
			go func() {
				defer wg.Done()
				url, e := m.EnsureBridge(src, nil, "")
				if e == nil && url != original {
					t.Errorf("probe moved browser from %s to %s", original, url)
				}
			}()
		}
		wg.Wait()
		select {
		case <-recovered:
		case <-time.After(10 * time.Second):
			t.Fatal("automatic recovery did not occur")
		}
		m.mu.Lock()
		next := m.Bridges[key]
		good := next != old && next.Port == old.Port && next.RefCount == 2 && xrayBridgeAlive(next)
		m.mu.Unlock()
		if !good {
			t.Fatal("recovery lost port, active references, or live process")
		}
		if err = waitSocks5Ready("127.0.0.1", next.Port, time.Second); err != nil {
			t.Fatal(err)
		}
	}
	m.ReleaseBridge(key)
	m.mu.Lock()
	refs := m.Bridges[key].RefCount
	m.mu.Unlock()
	if refs != 1 {
		t.Fatalf("release after recovery: got %d references", refs)
	}
}

func TestXrayRecoveryRetriesBusyOriginalPortWithoutReplacingIt(t *testing.T) {
	m, src := stabilityTestManager(t)
	died := make(chan struct{})
	resume := make(chan struct{})
	var resumeOnce sync.Once
	unblock := func() { resumeOnce.Do(func() { close(resume) }) }
	defer unblock()
	m.OnBridgeDied = func(string, error) { close(died); <-resume }
	recovered := make(chan struct{}, 1)
	m.OnBridgeRecovered = func(string) { recovered <- struct{}{} }
	original, key, err := m.AcquireBridge(src, nil, "")
	if err != nil {
		t.Fatal(err)
	}
	if _, _, err = m.AcquireBridge(src, nil, ""); err != nil {
		t.Fatal(err)
	}
	m.mu.Lock()
	old := m.Bridges[key]
	m.mu.Unlock()
	if err = old.Cmd.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	select {
	case <-died:
	case <-time.After(3 * time.Second):
		t.Fatal("exit monitor missing")
	}
	m.mu.Lock()
	initialError := old.LastError
	m.mu.Unlock()
	held, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", old.Port))
	if err != nil {
		t.Fatal(err)
	}
	defer held.Close()
	unblock()
	awaitStability(t, 5*time.Second, func() bool {
		m.mu.Lock()
		defer m.mu.Unlock()
		return m.Bridges[key] == old && old.LastError != "" && old.LastError != initialError
	})
	if _, err = m.EnsureBridge(src, nil, ""); err == nil {
		t.Fatal("probe falsely succeeded on failed original listener")
	}
	m.ReleaseBridge(key) // Release during recovery must affect the new generation.
	_ = held.Close()
	select {
	case <-recovered:
	case <-time.After(10 * time.Second):
		t.Fatal("recovery failed after port became available")
	}
	m.mu.Lock()
	next := m.Bridges[key]
	ok := next != old && next.Port == old.Port && next.RefCount == 1
	m.mu.Unlock()
	if !ok {
		t.Fatal("port or current reference count lost after retry")
	}
	if url, err := m.EnsureBridge(src, nil, ""); err != nil || url != original {
		t.Fatalf("after recovery: %s %v", url, err)
	}
}

func TestXrayProbePreservesPinnedUnhealthyBridge(t *testing.T) {
	old := &XrayBridge{NodeKey: "node", Port: 21001, RefCount: 2, Restarting: true}
	m := &XrayManager{Bridges: map[string]*XrayBridge{"node": old}}
	if _, ok := m.tryReuseBridge("node", false); ok {
		t.Fatal("unhealthy bridge reused")
	}
	if m.Bridges["node"] != old || old.Stopping || old.RefCount != 2 {
		t.Fatal("probe destroyed pinned recovery state")
	}
	replacement := &XrayBridge{Port: 21002, Running: true}
	if _, _, err := m.registerBridge("node", replacement, false); err == nil {
		t.Fatal("active port replacement accepted")
	}
	if m.Bridges["node"] != old {
		t.Fatal("failed publication removed old bridge")
	}
}

func TestXrayStopRejectsLatePublication(t *testing.T) {
	m := NewXrayManager(&config.Config{}, t.TempDir())
	m.StopAll()
	if _, _, err := m.registerBridge("late", &XrayBridge{Port: 1}, true); err == nil {
		t.Fatal("late bridge published after StopAll")
	}
	if len(m.Bridges) != 0 {
		t.Fatal("bridge resurrected after StopAll")
	}
	if _, _, err := m.AcquireBridge("socks5://test:dummy@127.0.0.1:9", nil, ""); err == nil {
		t.Fatal("stopped manager accepted new work")
	}
}

func TestXrayRecoveryBackoffIsBounded(t *testing.T) {
	expected := []time.Duration{0, time.Second, 2 * time.Second, 4 * time.Second, 8 * time.Second, 16 * time.Second, 30 * time.Second, 30 * time.Second}
	for i, want := range expected {
		if got := xrayRecoveryDelay(i); got != want {
			t.Fatalf("attempt %d: %s, want %s", i, got, want)
		}
	}
}

// Helper represents a live process whose TCP listener no longer speaks SOCKS.
// It is always an isolated child process, never a user's running proxy.
func TestXrayUnresponsiveHelper(t *testing.T) {
	port := os.Getenv("XRAY_TEST_HUNG_PORT")
	if port == "" {
		return
	}
	listener, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		os.Exit(2)
	}
	defer listener.Close()
	for {
		conn, err := listener.Accept()
		if err != nil {
			return
		}
		_ = conn.Close()
	}
}

func TestXrayHealthMonitorRecoversUnresponsiveProcess(t *testing.T) {
	m, _ := stabilityTestManager(t)
	port, err := nextAvailablePort()
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(os.Args[0], "-test.run=^TestXrayUnresponsiveHelper$")
	cmd.Env = append(os.Environ(), fmt.Sprintf("XRAY_TEST_HUNG_PORT=%d", port))
	hideWindow(cmd)
	if err = cmd.Start(); err != nil {
		t.Fatal(err)
	}
	key := "hung-test-node"
	outbound, _, err := buildDirectProxyBridgeOutbound("socks5://test:dummy@127.0.0.1:9")
	if err != nil {
		t.Fatal(err)
	}
	bridge := &XrayBridge{NodeKey: key, Port: port, Cmd: cmd, Pid: cmd.Process.Pid, Running: true, RefCount: 1, StartedAt: time.Now(), LastUsedAt: time.Now(), Outbounds: []interface{}{outbound}, Routes: []interface{}{map[string]interface{}{"type": "field", "inboundTag": []string{"socks-in"}, "outboundTag": "proxy-out"}}}
	bridge.startExitWatcher()
	defer func() { _ = cmd.Process.Kill(); _ = bridge.waitExit() }()
	m.mu.Lock()
	m.Bridges[key] = bridge
	m.mu.Unlock()
	recovered := make(chan struct{}, 1)
	m.OnBridgeRecovered = func(string) { recovered <- struct{}{} }
	go m.watchBridge(bridge, key)
	if _, reused := m.tryReuseBridge(key, false); reused {
		t.Fatal("hung listener reported ready")
	}
	m.mu.Lock()
	preserved := m.Bridges[key] == bridge && !bridge.Stopping && bridge.RefCount == 1
	m.mu.Unlock()
	if !preserved {
		t.Fatal("one failed probe killed an active bridge")
	}
	select {
	case <-recovered:
	case <-time.After(55 * time.Second):
		t.Fatal("local health monitor did not recover after consecutive failures")
	}
	m.mu.Lock()
	next := m.Bridges[key]
	ok := next != bridge && next.Port == port && next.RefCount == 1
	m.mu.Unlock()
	if !ok {
		t.Fatal("health recovery lost port or reference")
	}
	if err = waitSocks5Ready("127.0.0.1", port, time.Second); err != nil {
		t.Fatal(err)
	}
}

func TestXrayStopDuringRecoveryDoesNotRestart(t *testing.T) {
	m, src := stabilityTestManager(t)
	died := make(chan struct{})
	resume := make(chan struct{})
	var once sync.Once
	unblock := func() { once.Do(func() { close(resume) }) }
	defer unblock()
	m.OnBridgeDied = func(string, error) { close(died); <-resume }
	recovered := make(chan struct{}, 1)
	m.OnBridgeRecovered = func(string) { recovered <- struct{}{} }
	_, key, err := m.AcquireBridge(src, nil, "")
	if err != nil {
		t.Fatal(err)
	}
	m.mu.Lock()
	old := m.Bridges[key]
	m.mu.Unlock()
	if err = old.Cmd.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	select {
	case <-died:
	case <-time.After(3 * time.Second):
		t.Fatal("exit not detected")
	}
	m.StopAll()
	unblock()
	select {
	case <-recovered:
		t.Fatal("recovered after shutdown")
	case <-time.After(300 * time.Millisecond):
	}
	m.mu.Lock()
	empty := len(m.Bridges) == 0
	m.mu.Unlock()
	if !empty {
		t.Fatal("bridge resurrected after shutdown")
	}
}

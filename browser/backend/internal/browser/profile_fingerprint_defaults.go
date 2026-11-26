package browser

import (
	"fmt"
	"strings"
)

// effectiveRuntimeFingerprintArgs 定义了默认运行防泄露与网络加固参数。
var effectiveRuntimeFingerprintArgs = []string{
	"--disable-non-proxied-udp",                          // 彻底防止 WebRTC 泄露真实局域网/公网 IP
	"--webrtc-ip-handling-policy=disable_non_proxied_udp", // 现代 Chromium WebRTC 策略（双重防护）
	"--disable-quic",                                     // 禁用 HTTP/3 (QUIC) UDP 协议，强制所有流量走 TCP 代理隧道，杜绝 UDP 旁路泄露公网真实 IP
	"--proxy-bypass-list=<-loopback>",                    // 强制所有外部公网流量走代理，仅放行本地回环
}

var defaultWindowSizes = []string{
	"1280,800",
	"1366,768",
	"1440,900",
	"1536,864",
	"1600,900",
}

// ResolveDefaultWindowSize 根据 profileID 哈希确定性挑选视口尺寸，避免多账号撞车
func ResolveDefaultWindowSize(profileID string) string {
	pid := strings.TrimSpace(profileID)
	if pid == "" {
		return "1280,800"
	}
	var hash uint32
	for _, c := range pid {
		hash = hash*31 + uint32(c)
	}
	return defaultWindowSizes[hash%uint32(len(defaultWindowSizes))]
}

// EnsureRuntimeFingerprintArgs 补齐默认参数，但尊重用户对噪声开关的明确选择。
func EnsureRuntimeFingerprintArgs(args []string, profileID ...string) []string {
	out := append([]string{}, args...)

	// 强制补充所有的核心防泄露参数
	for _, defaultArg := range effectiveRuntimeFingerprintArgs {
		if !fingerprintArgPresent(out, defaultArg) {
			out = append(out, defaultArg)
		}
	}

	// 视口尺寸兜底：若未显式指定，依据 profileID 散列分派
	if !fingerprintArgPresent(out, "--window-size") {
		pid := ""
		if len(profileID) > 0 {
			pid = profileID[0]
		}
		out = append(out, fmt.Sprintf("--window-size=%s", ResolveDefaultWindowSize(pid)))
	}

	return out
}

func upgradeLegacyMinimalFingerprintArgs(args []string) []string {
	if !isLegacyMinimalFingerprintArgs(args) {
		return append([]string{}, args...)
	}
	return EnsureRuntimeFingerprintArgs(args)
}

func isLegacyMinimalFingerprintArgs(args []string) bool {
	if len(args) != 2 {
		return false
	}
	hasBrand := false
	hasPlatform := false
	for _, arg := range args {
		trimmed := strings.TrimSpace(arg)
		if strings.HasPrefix(trimmed, "--fingerprint-brand=") {
			hasBrand = true
		}
		if strings.HasPrefix(trimmed, "--fingerprint-platform=") {
			hasPlatform = true
		}
	}
	return hasBrand && hasPlatform
}

func fingerprintArgContains(args []string, expected string) bool {
	for _, arg := range args {
		if strings.TrimSpace(arg) == expected {
			return true
		}
	}
	return false
}

func fingerprintArgPresent(args []string, expected string) bool {
	key := strings.SplitN(strings.TrimSpace(expected), "=", 2)[0]
	for _, arg := range args {
		trimmed := strings.TrimSpace(arg)
		if trimmed == key || strings.HasPrefix(trimmed, key+"=") {
			return true
		}
	}
	return false
}

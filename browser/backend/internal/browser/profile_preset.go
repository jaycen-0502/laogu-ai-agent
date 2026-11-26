package browser

import (
	"encoding/json"
	"fmt"
	"math/rand"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// RegionPreset 包含地区环境专属配置
type RegionPreset struct {
	CountryName string   // 地区名称 (如 "美国", "日本")
	Languages   []string // 浏览器 Accept-Language
	Timezone    string   // 时区 (如 America/New_York)
	Latitude    float64  // 示例坐标 纬度
	Longitude   float64  // 示例坐标 经度
	UserAgents  []string // 常用桌面 User-Agent 库
}

// 预置地区模版
var regionPresets = map[string]RegionPreset{
	"US": {
		CountryName: "美国",
		Languages:   []string{"en-US,en;q=0.9"},
		Timezone:    "America/New_York",
		Latitude:    40.7128,
		Longitude:   -74.0060,
		UserAgents: []string{
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36",
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36",
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
		},
	},
	"JP": {
		CountryName: "日本",
		Languages:   []string{"ja-JP,ja;q=0.9,en-US;q=0.8,en;q=0.7"},
		Timezone:    "Asia/Tokyo",
		Latitude:    35.6762,
		Longitude:   139.6503,
		UserAgents: []string{
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36",
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36",
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
		},
	},
}

// 通用 User-Agent 库 (用于动态代理识别，同构 Windows Chrome 140+)
var defaultUserAgents = []string{
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36",
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36",
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
}

// 国家代码 -> Accept-Language 标头映射
var countryLanguageMap = map[string]string{
	"JP": "ja-JP,ja;q=0.9,en-US;q=0.8,en;q=0.7",
	"US": "en-US,en;q=0.9",
	"CN": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
	"GB": "en-GB,en;q=0.9,en-US;q=0.8",
	"KR": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
	"DE": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
	"SG": "en-SG,en;q=0.9,zh-SG;q=0.8",
	"HK": "zh-HK,zh;q=0.9,en-US;q=0.8",
	"TW": "zh-TW,zh;q=0.9,en-US;q=0.8",
	"FR": "fr-FR,fr;q=0.9,en-US;q=0.8",
	"CA": "en-CA,en;q=0.9,fr-CA;q=0.8",
	"AU": "en-AU,en;q=0.9,en-GB;q=0.8",
}

// 国家代码 -> 规范 RFC 5646 主语言代码映射（供 --lang 使用）
var countryPrimaryLangMap = map[string]string{
	"JP": "ja-JP",
	"US": "en-US",
	"CN": "zh-CN",
	"GB": "en-GB",
	"KR": "ko-KR",
	"DE": "de-DE",
	"SG": "en-SG",
	"HK": "zh-HK",
	"TW": "zh-TW",
	"FR": "fr-FR",
	"CA": "en-CA",
	"AU": "en-AU",
}

// IPInfo 存储从代理节点解析到的 IP 地理元数据
type IPInfo struct {
	Status      string  `json:"status"`
	CountryCode string  `json:"countryCode"`
	Timezone    string  `json:"timezone"`
	Lat         float64 `json:"lat"`
	Lon         float64 `json:"lon"`
}

// FetchIPInfoViaProxy 通过指定代理访问 HTTPS IP 接口获取地理与时区数据（禁止明文 HTTP 泄露出口查询）
func FetchIPInfoViaProxy(proxyURLStr string) (*IPInfo, error) {
	client := &http.Client{Timeout: 10 * time.Second}

	if proxyURLStr != "" {
		proxyURL, err := url.Parse(proxyURLStr)
		if err != nil {
			return nil, fmt.Errorf("代理 URL 格式错误: %v", err)
		}
		client.Transport = &http.Transport{
			Proxy: http.ProxyURL(proxyURL),
		}
	}

	resp, err := client.Get("https://ipwho.is/")
	if err == nil {
		defer resp.Body.Close()
		var raw struct {
			Success     bool    `json:"success"`
			CountryCode string  `json:"country_code"`
			Latitude    float64 `json:"latitude"`
			Longitude   float64 `json:"longitude"`
			Timezone    struct {
				ID string `json:"id"`
			} `json:"timezone"`
		}
		if decErr := json.NewDecoder(resp.Body).Decode(&raw); decErr == nil && raw.Success && raw.Timezone.ID != "" {
			return &IPInfo{
				Status:      "success",
				CountryCode: raw.CountryCode,
				Timezone:    raw.Timezone.ID,
				Lat:         raw.Latitude,
				Lon:         raw.Longitude,
			}, nil
		}
	}

	resp2, err2 := client.Get("https://ipapi.co/json/")
	if err2 != nil {
		if err != nil {
			return nil, fmt.Errorf("通过代理拉取 HTTPS IP 信息失败: %v", err)
		}
		return nil, fmt.Errorf("通过代理拉取 HTTPS IP 信息失败: %v", err2)
	}
	defer resp2.Body.Close()

	var raw2 struct {
		CountryCode string  `json:"country_code"`
		Timezone    string  `json:"timezone"`
		Latitude    float64 `json:"latitude"`
		Longitude   float64 `json:"longitude"`
	}
	if err := json.NewDecoder(resp2.Body).Decode(&raw2); err != nil {
		return nil, fmt.Errorf("解析 IP 元数据失败: %v", err)
	}
	if strings.TrimSpace(raw2.Timezone) == "" {
		return nil, fmt.Errorf("HTTPS IP 查询接口未返回有效时区")
	}

	return &IPInfo{
		Status:      "success",
		CountryCode: raw2.CountryCode,
		Timezone:    raw2.Timezone,
		Lat:         raw2.Latitude,
		Lon:         raw2.Longitude,
	}, nil
}

// getAutoExtensionFlags 自动检测并返回挂载 ScriptCat 等扩展程序的 Flag
func getAutoExtensionFlags() []string {
	var extFlags []string
	execDir, err := os.Getwd()
	if err != nil {
		return extFlags
	}

	// 优先寻找 ./extensions/scriptcat，其次寻找根目录下的 ./scriptcat
	possiblePaths := []string{
		filepath.Join(execDir, "extensions", "scriptcat"),
		filepath.Join(execDir, "scriptcat"),
	}

	var validExtPaths []string
	for _, p := range possiblePaths {
		if info, err := os.Stat(p); err == nil && info.IsDir() {
			validExtPaths = append(validExtPaths, p)
			break // 匹配到一个即可
		}
	}

	if len(validExtPaths) > 0 {
		extPathStr := validExtPaths[0]
		extFlags = append(extFlags,
			fmt.Sprintf("--disable-extensions-except=%s", extPathStr),
			fmt.Sprintf("--load-extension=%s", extPathStr),
		)
	}

	return extFlags
}

func buildPresetCoreArgs(timezone, primaryLang, acceptLang, userAgent string, noiseSeed int64, cpuCores int) []string {
	return []string{
		fmt.Sprintf("--timezone=%s", timezone),
		fmt.Sprintf("--lang=%s", primaryLang),
		fmt.Sprintf("--accept-lang=%s", acceptLang),
		fmt.Sprintf("--user-agent=%s", userAgent),
		fmt.Sprintf("--fingerprint=%d", noiseSeed),
		fmt.Sprintf("--fingerprint-hardware-concurrency=%d", cpuCores),
		"--disable-blink-features=AutomationControlled",
		"--no-first-run",
		"--no-default-browser-check",
		"--password-store=basic",
		"--use-mock-keychain",
		"--hide-crash-restore-bubble",
	}
}

// GeneratePresetLaunchArgs 一键生成指定固定地区且带【随机参数扰动】的启动 Flag 列表
func GeneratePresetLaunchArgs(region string) ([]string, error) {
	preset, exists := regionPresets[region]
	if !exists {
		return nil, fmt.Errorf("未知的地区预置类型: %s", region)
	}

	r := rand.New(rand.NewSource(time.Now().UnixNano()))
	selectedUA := preset.UserAgents[r.Intn(len(preset.UserAgents))]
	cpuCores := []int{4, 8, 12, 16}[r.Intn(4)]
	randomNoiseSeed := r.Int63() & 0x7FFFFFFF
	if randomNoiseSeed == 0 {
		randomNoiseSeed = 1000000 + r.Int63n(9000000)
	}

	presetLang := strings.Split(preset.Languages[0], ",")[0]
	args := buildPresetCoreArgs(preset.Timezone, presetLang, preset.Languages[0], selectedUA, randomNoiseSeed, cpuCores)
	args = append(args, getAutoExtensionFlags()...)

	return EnsureRuntimeFingerprintArgs(args), nil
}

// GenerateDynamicPresetArgs 根据输入的代理 IP 自动匹配时区/语言，硬件与指纹 Seed 保持全随机
func GenerateDynamicPresetArgs(proxyURL string) ([]string, int64, error) {
	r := rand.New(rand.NewSource(time.Now().UnixNano()))

	ipInfo, err := FetchIPInfoViaProxy(proxyURL)
	if err != nil {
		// 降级预案：若代理未能联网/不通，默认兜底使用美国纽约参数，保证服务不中断
		ipInfo = &IPInfo{
			CountryCode: "US",
			Timezone:    "America/New_York",
			Lat:         40.7128,
			Lon:         -74.0060,
		}
	}

	selectedUA := defaultUserAgents[r.Intn(len(defaultUserAgents))]
	cpuCores := []int{4, 8, 12, 16}[r.Intn(4)]
	randomNoiseSeed := r.Int63() & 0x7FFFFFFF
	if randomNoiseSeed == 0 {
		randomNoiseSeed = 1000000 + r.Int63n(9000000)
	}

	langHeader, exists := countryLanguageMap[ipInfo.CountryCode]
	if !exists {
		langHeader = "en-US,en;q=0.9"
	}
	primaryLang, hasPrimary := countryPrimaryLangMap[ipInfo.CountryCode]
	if !hasPrimary {
		primaryLang = "en-US"
	}

	args := buildPresetCoreArgs(ipInfo.Timezone, primaryLang, langHeader, selectedUA, randomNoiseSeed, cpuCores)
	args = append(args, getAutoExtensionFlags()...)

	return EnsureRuntimeFingerprintArgs(args), randomNoiseSeed, nil
}

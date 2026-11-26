# Xray 稳定性修复记录（2026-09-09）

目标是避免桥接失效后浏览器仍指向旧端口、测速误拆活动桥接，以及 TLS 嗅探改写目标带来的部分网页兼容性问题。范围为 Xray；继续保持连接栈隔离，不切换到其他核心或直连。

## 实现

- runtime_tuning.go：浏览器 SOCKS 入站 sniffing.routeOnly=true，保留原目标。
- xray_bridge_launch.go：发布桥接成功即启动一次生命周期监控；EnsureBridge 从复用到启动全程使用单节点锁；活动引用存在而桥接未就绪时返回明确暂不可用错误。配置预检有超时与管理器关闭取消。
- xray_bridge_store.go：复用时不持有全局锁进行网络 I/O；使用退出通道判断进程状态，避免并发读 Cmd.ProcessState；有引用的桥接禁止更换端口；新代桥接发布时转移当前引用数而不是启动前快照；管理器关闭后拒绝发布。
- xray_bridge_runtime.go：进程退出和本地 SOCKS 连续失效进入原端口恢复。每 15 秒探测本地协议，连续 3 次失败才处理，单个目标网站访问失败不触发全局重启。重试间隔 1/2/4/8/16/30 秒并封顶，保留失败占位对象以保证端口和引用不丢失。正常运行一分钟后重置连续崩溃退避。
- types.go：记录进程启动时间、重启计数与只启动一次的监控标记。
- xray.go：恢复通知回调。
- app_startup.go / frontend/src/App.tsx：恢复中与恢复成功通知。
- parser_clash_v_protocols.go：修复 VLESS REALITY YAML 兼容性。`reality-opts:` 因手写缩进为空时会恢复落到节点顶层的 `public-key`/`short-id`；兼容 kebab-case、camelCase、snake_case 和 URI 常用别名；缺少公钥时在导入/校验阶段直接给出可操作错误，不再生成表面可检测、实际无法握手的 Xray 配置。
- frontend/src/modules/browser/utils/normalizeRealityImport.ts：手工导入和订阅刷新统一规范化 REALITY 字段，保存为标准嵌套 YAML。
- xray_runtime_config.go / xray_runtime_dns.go：代理服务器地址为域名时使用 Xray 内置 DNS，显式启用 TTL 缓存并关闭过期记录继续服务。缓存到期后的新连接会重新查询节点域名，因此域名切换 IP 不需要重启浏览器；节点地址为固定 IP 或用户已设置策略时不覆盖。

## 验证

- `go test ./backend/... -count=1 -timeout=120s`：全部通过（代理包约 74 秒，含实际 45 秒健康检查周期测试）。
- 新增 HTTP 完整传输测试随后单独通过：`go test ./backend/internal/proxy -run '^TestXrayRecoveryRestoresHTTP' -v -count=1 -timeout=30s`。
- `xray_reality_yaml_test.go`：错缩进恢复、字段别名、缺公钥拒绝、管理器校验和随包 Xray 离线预检通过。
- `xray_dns_refresh_test.go`：域名节点启用内置 DNS、固定 IP 不处理、显式策略不覆盖、默认及自定义 DNS 均启用 TTL 刷新策略。
- `go vet ./backend/internal/proxy`：通过。
- `npm run build:keep`：TypeScript、Vite 构建通过。
- `wails build -s -skipbindings -m -nosyncgomod -trimpath -o Laogu-Browser-xray-stability-20260909.exe`：通过。
- 定向 diff 空白检查通过。

回归测试文件：
- `backend/internal/proxy/xray_stability_test.go`：真实进程三轮退出与八路并发复用；原端口占用与释放；引用在恢复期间释放；管理器关闭期间的恢复取消；进程存活但协议不响应；退避上限；拒绝覆盖活动端口。
- `backend/internal/proxy/xray_sniffing_integration_test.go`：真实 Xray、本地 SOCKS 上游截获目标，验证可见 SNI 不覆盖请求地址。
- `backend/internal/proxy/xray_http_recovery_test.go`：本地 HTTP 服务返回完整内容，Xray 退出恢复后仍通过原端口并发读取 8 次。
- `backend/internal/proxy/xray_reality_yaml_test.go`：VLESS REALITY YAML 导入回归与真实 Xray 配置预检。
- `backend/internal/proxy/xray_dns_refresh_test.go`：节点域名解析策略与缓存过期行为配置回归。

所有故障注入仅作用于测试创建的子进程及临时目录。没有结束用户代理或实际浏览器。测试内核为仓库自带 Xray 26.7.28；生命周期测试支持 XRAY_TEST_BINARY 指定测试内核。没有长期真实节点 soak test，也未运行 Go race detector（本机 CGO_ENABLED=0）。

## 产物与回退

更新包：`release/xray-stability-20260909/Laogu-Browser-Xray稳定性更新包.zip`，含更新程序、SHA256 与使用说明；不包含数据、节点凭据或浏览器内核。
原 EXE 未被覆盖。用户关闭管理器及浏览器实例后，在原安装目录备份并替换 EXE 即可；保留 bin、data、config.yaml 等目录文件。没有数据库迁移。

本次编辑前文件备份：`../source-backups/pre-xray-stability-20260909/`。其中 app_startup.go 保留了任务开始前已有改动。当前工作目录还有其他既有未提交工作；构建基于整个当前目录，稳定性补丁只涉及上述文件及新增测试/记录，不应整体回滚其他工作。

已知边界：内核退出会终止已有连接，恢复后可继续新请求，失败页面可能需要刷新；本地桥接就绪不能替代特定网站端到端探测；证书固定缓存轮换和 sing-box/Mihomo 恢复逻辑不在本次改动内。

节点域名换 IP 时，正在传输的旧 TCP 连接不会被强制中断；DNS TTL 到期后的新连接会查询并使用新 IP。实际生效时间仍受域名权威 DNS 返回的 TTL 和上游 DNS 更新速度约束。

VLESS REALITY 推荐模板结构（字段内容请替换为节点实际值）：

```yaml
- name: reality-node
  type: vless
  server: example.com
  port: 443
  uuid: your-uuid
  tls: true
  network: tcp
  flow: xtls-rprx-vision
  servername: cover.example.com
  reality-opts:
    public-key: your-public-key
    short-id: your-short-id
  client-fingerprint: chrome
```
# 1.0.8 智能导入与 DNS 输入

- “订阅 / 链接 / YAML”输入框可直接粘贴一个或多个 `vless://` 链接，每行一个，并自动转换为原有 Clash YAML 导入流程。
- 修正 VLESS URI 中 `security=reality` 被误生成为普通 TLS 的问题，完整保留 `pbk`、`sid`、`spx`、SNI 与浏览器指纹。
- 自定义 DNS 支持换行、空格、中英文逗号和分号；自动去重，支持 IP、IP:端口、IPv6、DoH，并继续兼容完整 `dns:` YAML。
- DNS 在预览和最终保存时都进行校验，错误信息会指出具体地址，留空使用内置 DNS 与缓存刷新策略。

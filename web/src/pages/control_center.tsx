import { useEffect, useMemo, useState } from "react";
import { apiClient, ApiError, jsonBody } from "../api/client";
import type { ControlOverview, ControlProfile, ControlProfileDetail } from "../types";

const fmt = (value?: string | null) => value ? new Date(value).toLocaleString("zh-CN") : "-";
const numberText = (value?: number | null) => (value ?? 0).toLocaleString("zh-CN");
const errorText = (value: unknown) => value instanceof ApiError ? value.message : "请求失败，请稍后重试";
const stateLabel: Record<string, string> = {
  ONLINE: "在线",
  OFFLINE: "离线",
  PENDING: "等待中",
  DISPATCHED: "已派发",
  RUNNING: "运行中",
  STOPPED: "已停止",
  STOPPING: "停止中",
  STARTING: "启动中",
  SUCCESS: "成功",
  FAILED: "失败",
  ERROR: "异常",
  TIMEOUT: "超时",
  CANCELLED: "已取消",
  CANCEL_REQUESTED: "取消中",
  LOGGED_IN: "已登录",
  NOT_LOGGED_IN: "未登录",
  EXPIRED: "已过期",
  ENABLED: "已启用",
  DISABLED: "已禁用",
  REVOKED: "已撤销",
  DENIED: "已拒绝",
  CREATED: "已创建",
  ACTIVE: "有效",
  UNKNOWN: "未知",
};
const label = (value?: string | null) => stateLabel[value || "UNKNOWN"] || value || "未知";

function State({ value }: { value?: string | null }) {
  const text = value || "UNKNOWN";
  return <span className={`state state-${text.toLowerCase()}`}>{label(text)}</span>;
}

export function ControlCenterPage() {
  const [data, setData] = useState<ControlOverview | null>(null);
  const [detail, setDetail] = useState<ControlProfileDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshing, setRefreshing] = useState(false);

  const [searchQuery, setSearchQuery] = useState("");
  const [agentFilter, setAgentFilter] = useState("ALL");
  const [statusFilter, setStatusFilter] = useState("ALL");

  const [cmdBusy, setCmdBusy] = useState(false);
  const [cmdNotice, setCmdNotice] = useState("");
  const [keywordsInput, setKeywordsInput] = useState("");
  const [aiReplyRatioInput, setAiReplyRatioInput] = useState("0.7");
  const [maxFollowsInput, setMaxFollowsInput] = useState("15");
  const [actionMinDelayInput, setActionMinDelayInput] = useState("4");

  const load = async (initial = false) => {
    if (initial) setLoading(true); else setRefreshing(true);
    try { setData(await apiClient<ControlOverview>("/control/overview?recent_limit=20")); setError(""); }
    catch (exc) { setError(errorText(exc)); }
    finally { setLoading(false); setRefreshing(false); }
  };

  useEffect(() => {
    void load(true);
    const timer = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(timer);
  }, []);

  const openProfile = async (profileRecordId: string) => {
    setCmdNotice("");
    try { setDetail(await apiClient<ControlProfileDetail>(`/control/profiles/${profileRecordId}`)); }
    catch (exc) { setError(errorText(exc)); }
  };

  const dispatchCommand = async (
    profile: ControlProfile,
    commandType: "START_PROFILE" | "STOP_PROFILE" | "REFRESH_PROFILE" | "UPDATE_KEYWORDS" | "UPDATE_PARAMS",
    payload: Record<string, unknown> = {},
    successText?: string,
  ) => {
    setCmdBusy(true);
    setCmdNotice("");
    try {
      await apiClient("/commands", jsonBody({
        agent_id: profile.agent_id,
        profile_id: profile.profile_id,
        command_type: commandType,
        payload,
      }));
      setCmdNotice(successText || `已下发指令 ${commandType}，等待运行端回执`);
      await load();
      await openProfile(profile.profile_record_id);
    } catch (exc) {
      setCmdNotice(`指令下发失败：${errorText(exc)}`);
    } finally {
      setCmdBusy(false);
    }
  };

  const handlePushKeywords = async () => {
    if (!detail) return;
    const keywords = keywordsInput
      .split(/[\n,，]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    if (!keywords.length) {
      setCmdNotice("请至少填写 1 个拓客关键词（换行或逗号分隔）");
      return;
    }
    await dispatchCommand(
      detail.profile,
      "UPDATE_KEYWORDS",
      { keywords },
      `已推送 ${keywords.length} 个关键词到 ${detail.profile.profile_id}`,
    );
  };

  const handlePushParams = async () => {
    if (!detail) return;
    const ratio = Math.max(0, Math.min(1, Number(aiReplyRatioInput) || 0.7));
    const maxFollows = Math.max(1, Math.min(200, Math.round(Number(maxFollowsInput) || 15)));
    const minDelay = Math.max(1, Math.min(60, Number(actionMinDelayInput) || 4));
    await dispatchCommand(
      detail.profile,
      "UPDATE_PARAMS",
      {
        ai_reply_ratio: ratio,
        max_follows: maxFollows,
        action_min_delay: minDelay,
      },
      `已下发运行时参数到 ${detail.profile.profile_id}`,
    );
  };

  const filteredProfiles = useMemo(() => {
    const items = data?.profiles || [];
    const needle = searchQuery.trim().toLowerCase();
    return items.filter((item) => {
      if (agentFilter !== "ALL" && item.agent_id !== agentFilter) return false;
      if (statusFilter === "RUNNING" && item.browser_status !== "RUNNING") return false;
      if (statusFilter === "OFFLINE" && item.browser_status !== "OFFLINE" && item.browser_status !== "STOPPED") return false;
      if (statusFilter === "NOT_LOGGED_IN" && item.login_status !== "NOT_LOGGED_IN" && item.login_status !== "UNKNOWN") return false;
      if (statusFilter === "ERROR" && item.browser_status !== "ERROR" && item.account_status !== "ERROR" && item.proxy_status === "OK") return false;
      if (needle) {
        const hay = `${item.profile_id} ${item.x_username} ${item.proxy_name} ${item.exit_ip} ${item.agent_name}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [data, searchQuery, agentFilter, statusFilter]);

  if (loading && !data) return <div className="loading">正在加载统一控制中心…</div>;
  if (error && !data) return <><div className="page-title"><div><h1>统一控制中心</h1></div></div><div className="alert error">{error}</div></>;
  if (!data) return null;
  const s = data.summary;
  const highRiskClusters = (data.proxy_ip_clusters || []).filter((c) => c.high_risk);
  return <>
    <div className="page-title">
      <div><h1>统一控制中心</h1><p className="muted">统一查看 Workspace、Agent、Profile、Account、Task、Script 和 AI 状态 · {fmt(data.generated_at)}</p></div>
      <button onClick={() => void load()} disabled={refreshing}>{refreshing ? "刷新中…" : "刷新状态"}</button>
    </div>
    {error && <div className="alert error">{error}</div>}
    {highRiskClusters.length > 0 && (
      <div className="alert error">
        ⚠️ 检测到高密度同出口 IP/代理聚集（单节点 ≥ 5 账号）：
        {highRiskClusters.map((c) => `${c.endpoint} (${c.count} 个账号: ${c.sample_profiles.slice(0, 3).join(", ")})`).join("；")}
        。建议在控制中心分散代理出口以降低 X 风控关联风险。
      </div>
    )}
    <div className="metrics control-metrics">
      <div className="metric-card"><span>工作区</span><strong>{s.workspace_count}</strong></div>
      <div className="metric-card good"><span>在线运行端</span><strong>{s.online_agents}/{s.agent_count}</strong></div>
      <div className="metric-card"><span>浏览器环境</span><strong>{s.profile_count}</strong></div>
      <div className="metric-card good"><span>已登录账号</span><strong>{s.logged_in_accounts}/{s.account_count}</strong></div>
      <div className="metric-card"><span>等待 / 运行任务</span><strong>{s.pending_tasks} / {s.running_tasks}</strong></div>
      <div className="metric-card good"><span>成功任务</span><strong>{s.success_tasks}</strong></div>
      <div className="metric-card bad"><span>失败 / 超时任务</span><strong>{s.failed_tasks}</strong></div>
      <div className="metric-card"><span>AI Token</span><strong>{numberText(s.ai_total_tokens)}</strong></div>
    </div>

    <div className="control-stat-strip">
      <span>脚本：<strong>{s.enabled_scripts}/{s.script_count}</strong> 启用</span>
      <span>AI Provider：<strong>{s.enabled_providers}</strong> 个启用</span>
      <span>AI 请求：<strong>{s.ai_request_count}</strong></span>
      <span>分析：<strong>{s.analysis_count}</strong></span>
      <span>话术：<strong>{s.writing_count}</strong></span>
      <span>生图：<strong>{s.image_count}</strong></span>
      <span>今日关注：<strong>{numberText(s.today_follows)}</strong></span>
      <span>今日评论：<strong>{numberText(s.today_comments)}</strong></span>
    </div>

    <section className="panel"><div className="section-heading"><h2>运行端</h2><span className="muted">当前数据范围：{data.scope === "global" ? "全部工作区" : "当前工作区"}</span></div>
      {data.agents.length ? <div className="control-agent-grid">{data.agents.map((agent) => <article className="control-agent-card" key={agent.agent_id}>
        <div className="control-card-head"><div><strong>{agent.agent_name}</strong><small>{agent.machine_name}</small></div><State value={agent.status} /></div>
        <div className="control-card-stats"><span>Profile <b>{agent.profile_total}</b></span><span>等待 <b>{agent.pending_tasks}</b></span><span>运行 <b>{agent.running_tasks}</b></span></div>
        <small className="muted">最近心跳：{fmt(agent.last_heartbeat)} · v{agent.client_version || "-"}</small>
      </article>)}</div> : <div className="empty">暂无运行端</div>}
    </section>

    <section className="panel"><div className="section-heading"><h2>Profile / Account</h2><span className="muted">点击一行查看任务详情或远程下发控制指令（显示 {filteredProfiles.length} / {data.profiles.length}）</span></div>
      <div className="toolbar" style={{ marginBottom: "12px" }}>
        <input
          placeholder="搜索账号、Profile ID 或代理..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />
        <select value={agentFilter} onChange={(e) => setAgentFilter(e.target.value)}>
          <option value="ALL">全部运行端 ({data.agents.length})</option>
          {data.agents.map((a) => (
            <option key={a.agent_id} value={a.agent_id}>{a.agent_name} ({label(a.status)})</option>
          ))}
        </select>
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="ALL">全部状态</option>
          <option value="RUNNING">运行中</option>
          <option value="OFFLINE">离线 / 已停止</option>
          <option value="NOT_LOGGED_IN">未登录 / 未知</option>
          <option value="ERROR">异常告警</option>
        </select>
      </div>
      {filteredProfiles.length ? <div className="table-wrap"><table><thead><tr><th>Profile</th><th>账号</th><th>代理节点</th><th>今日执行</th><th>Agent</th><th>浏览器</th><th>登录</th><th>当前任务</th><th>最近状态</th></tr></thead><tbody>{filteredProfiles.map((profile) => <tr className="clickable" key={profile.profile_record_id} onClick={() => void openProfile(profile.profile_record_id)}>
        <td><strong>{profile.x_username || profile.profile_id}</strong><div className="mono">{profile.profile_id}</div></td>
        <td>{profile.x_username || "-"}<div className="muted">{label(profile.account_status)}</div></td>
        <td>{profile.proxy_name || profile.proxy_id || "直连/未配置"}<div className="muted mono">{profile.proxy_host ? `${profile.proxy_host}${profile.proxy_port ? `:${profile.proxy_port}` : ""}` : "-"}{profile.exit_ip ? ` · ${profile.exit_ip}` : ""}</div></td>
        <td><strong>赞 {numberText(profile.today_metrics?.likes)} · 关 {numberText(profile.today_metrics?.follows)} · 评 {numberText(profile.today_metrics?.comments)}</strong><div className="muted">扫描 {numberText(profile.today_metrics?.scanned_posts)} · {numberText(profile.today_metrics?.automation_runs)} 次</div></td>
        <td>{profile.agent_name || profile.agent_id.slice(0, 10)}</td>
        <td><State value={profile.browser_status} /></td>
        <td><State value={profile.login_status} /></td>
        <td>{profile.current_task ? <><State value={profile.current_task.status} /><div className="mono">{profile.current_task.task_id.slice(0, 10)}</div></> : "-"}</td>
        <td>{profile.task_count} 个任务</td>
      </tr>)}</tbody></table></div> : <div className="empty">暂无匹配的 Profile</div>}
    </section>

    <div className="grid-2 control-lower-grid">
      <section className="panel"><h2>最近任务</h2>{data.recent_tasks.length ? <div className="control-event-list">{data.recent_tasks.map((task) => <div className="control-event" key={task.task_id}><div><strong>{task.script_name || task.task_type}</strong><small>{task.profile_id} · {fmt(task.created_at)}</small></div><State value={task.status} /></div>)}</div> : <div className="empty">暂无任务</div>}</section>
      <section className="panel"><h2>最近活动</h2>{data.recent_activities.length ? <div className="control-event-list">{data.recent_activities.map((activity) => <div className="control-event" key={activity.activity_id}><div><strong>{activity.summary || activity.activity_type}</strong><small>{activity.profile_id} · {fmt(activity.timestamp)}</small></div><State value={activity.status} /></div>)}</div> : <div className="empty">暂无活动</div>}</section>
    </div>

    <section className="panel"><h2>最近审计</h2>{data.recent_audits.length ? <div className="table-wrap"><table><thead><tr><th>时间</th><th>动作</th><th>结果</th><th>资源</th><th>消息</th></tr></thead><tbody>{data.recent_audits.map((item) => <tr key={item.audit_id}><td>{fmt(item.timestamp)}</td><td>{item.action}</td><td><State value={item.result} /></td><td className="mono">{item.resource_type} / {item.resource_id.slice(0, 12)}</td><td>{item.message || "-"}</td></tr>)}</tbody></table></div> : <div className="empty">暂无审计记录</div>}</section>

    {detail && <div className="control-detail-backdrop" onClick={() => setDetail(null)}><section className="panel control-detail" onClick={(event) => event.stopPropagation()}>
      <div className="section-heading"><div><h2>{detail.profile.x_username || detail.profile.profile_id}</h2><p className="muted">{detail.profile.profile_id} · {detail.agent?.agent_name || detail.profile.agent_id}</p></div><button onClick={() => setDetail(null)}>关闭</button></div>
      <div className="control-detail-summary"><span>浏览器 <State value={detail.profile.browser_status} /></span><span>登录 <State value={detail.profile.login_status} /></span><span>账号 <State value={detail.profile.account_status} /></span><span>代理 <strong>{detail.profile.proxy_name || detail.profile.proxy_id || "直连/未配置"}</strong></span><span>任务 <strong>{detail.tasks.length}</strong></span></div>
      <h3>远程控制中心指令</h3>
      <div className="row-actions" style={{ marginBottom: "10px" }}>
        <button type="button" className="primary" disabled={cmdBusy} onClick={() => void dispatchCommand(detail.profile, "START_PROFILE", {}, `已发送启动浏览器指令给 ${detail.profile.profile_id}`)}>启动浏览器</button>
        <button type="button" disabled={cmdBusy} onClick={() => void dispatchCommand(detail.profile, "STOP_PROFILE", {}, `已发送停止浏览器指令给 ${detail.profile.profile_id}`)}>停止浏览器</button>
        <button type="button" disabled={cmdBusy} onClick={() => void dispatchCommand(detail.profile, "REFRESH_PROFILE", {}, `已发送刷新状态指令给 ${detail.profile.profile_id}`)}>刷新档案状态</button>
        {detail.agent?.status !== "ONLINE" && <span className="muted">（当前运行端离线，指令将排队等待上线拉取）</span>}
      </div>
      <div className="grid-2" style={{ marginBottom: "12px" }}>
        <div style={{ display: "grid", gap: "8px" }}>
          <label>热更新拓客关键词（逗号或换行分隔）
            <textarea rows={2} placeholder="例如：東京カフェ, 日本日常, 新宿ランチ" value={keywordsInput} onChange={(e) => setKeywordsInput(e.target.value)} />
          </label>
          <button type="button" disabled={cmdBusy} onClick={() => void handlePushKeywords()}>推送关键词至本地控制端</button>
        </div>
        <div style={{ display: "grid", gap: "8px" }}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: "8px" }}>
            <label>AI 回复比例<input type="number" step="0.1" min="0" max="1" value={aiReplyRatioInput} onChange={(e) => setAiReplyRatioInput(e.target.value)} /></label>
            <label>单轮关注上限<input type="number" min="1" max="200" value={maxFollowsInput} onChange={(e) => setMaxFollowsInput(e.target.value)} /></label>
            <label>最小动作间隔(秒)<input type="number" min="1" max="60" value={actionMinDelayInput} onChange={(e) => setActionMinDelayInput(e.target.value)} /></label>
          </div>
          <button type="button" disabled={cmdBusy} onClick={() => void handlePushParams()}>下发风控与节奏参数</button>
        </div>
      </div>
      {cmdNotice && <div className="alert" style={{ marginBottom: "12px" }}>{cmdNotice}</div>}
      <h3>今日自动化执行</h3><div className="control-stat-strip"><span>运行 <strong>{numberText(detail.today_metrics.automation_runs)}</strong></span><span>点赞 <strong>{numberText(detail.today_metrics.likes)}</strong></span><span>关注 <strong>{numberText(detail.today_metrics.follows)}</strong></span><span>评论 <strong>{numberText(detail.today_metrics.comments)}</strong></span><span>扫描帖子 <strong>{numberText(detail.today_metrics.scanned_posts)}</strong></span></div>
      <h3>任务历史</h3>{detail.tasks.length ? <div className="control-event-list">{detail.tasks.slice(0, 20).map((task) => <div className="control-event" key={task.task_id}><div><strong>{task.script_name || task.task_type}</strong><small>{fmt(task.created_at)} · {task.error || task.task_id}</small></div><State value={task.status} /></div>)}</div> : <div className="empty">暂无任务</div>}
      <h3>活动历史</h3>{detail.activities.length ? <div className="control-event-list">{detail.activities.slice(0, 20).map((activity) => <div className="control-event" key={activity.activity_id}><div><strong>{activity.summary}</strong><small>{fmt(activity.timestamp)}</small></div><State value={activity.status} /></div>)}</div> : <div className="empty">暂无活动</div>}
    </section></div>}
  </>;
}

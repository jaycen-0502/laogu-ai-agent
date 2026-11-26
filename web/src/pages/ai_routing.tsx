import React, { useEffect, useState } from "react";
import { apiClient, ApiError, jsonBody } from "../api/client";
import type { User } from "../types";

const errorText = (value: unknown) =>
  value instanceof ApiError ? value.message : "请求失败，请稍后重试";

type RelayConfig = {
  base_url: string;
  api_key: string;
  api_key_masked?: string;
  has_api_key?: boolean;
  default_model: string;
  fallback_model: string;
  fallback_mode?: "CURRENT_RELAY" | "SPECIFIC_RELAY" | "MULTI_RELAY_CHAIN";
  fallback_relay_id?: number | null;
  active_relay_id?: number | null;
  timeout: number;
};

type XPersonaItem = {
  id: number;
  account_id: string;
  persona_name: string;
  system_prompt: string;
  custom_model: string;
  temperature: number;
  updated_at?: string | null;
};

type RelayNode = {
  id: number;
  name: string;
  base_url: string;
  api_key?: string;
  api_key_masked?: string;
  has_api_key?: boolean;
  default_model: string;
  fallback_model: string;
  timeout: number;
  is_active: number;
  enable_fallback: number;
  priority: number;
  updated_at?: string;
};

type ModelItem = {
  id: number;
  model_name: string;
  model_code: string;
  provider: string;
  category: string;
  status: number;
};

type PingResult = {
  code: number;
  status: string;
  model_tested: string;
  latency: string;
  sample_response: string;
};

export function AIRoutingPage({ user }: { user: User }) {
  // --- 通道配置 ---
  const [relayConfig, setRelayConfig] = useState<RelayConfig>({
    base_url: "https://api.openai.com/v1",
    api_key: "",
    default_model: "gpt-4o-mini",
    fallback_model: "deepseek-chat",
    fallback_mode: "CURRENT_RELAY",
    fallback_relay_id: null,
    timeout: 15,
  });
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [showApiKey, setShowApiKey] = useState(false);
  const [savingConfig, setSavingConfig] = useState(false);

  // --- 中转站多节点池 ---
  const [relayNodes, setRelayNodes] = useState<RelayNode[]>([]);
  const [showNodeModal, setShowNodeModal] = useState(false);
  const [editingNodeId, setEditingNodeId] = useState<number | null>(null);
  const [nodeForm, setNodeForm] = useState({
    name: "",
    base_url: "",
    api_key: "",
    default_model: "gpt-4o-mini",
    fallback_model: "deepseek-chat",
    timeout: 15,
    enable_fallback: 1,
    priority: 0,
  });
  const [switchingRelayId, setSwitchingRelayId] = useState<number | null>(null);

  // 节点单独测速状态
  const [pingingRelayId, setPingingRelayId] = useState<number | null>(null);
  const [relayPingResults, setRelayPingResults] = useState<
    Record<number, { latency: string; status: string; sample: string; error?: string }>
  >({});

  // 弹窗内部一键检测模型状态
  const [modalDetecting, setModalDetecting] = useState(false);
  const [modalDetectNotice, setModalDetectNotice] = useState("");
  const [modalDetectedModels, setModalDetectedModels] = useState<ModelItem[]>([]);

  // --- 模型字典 ---
  const [models, setModels] = useState<ModelItem[]>([]);
  const [newModel, setNewModel] = useState({
    model_name: "",
    model_code: "",
    provider: "OpenAI",
    category: "日常高频破冰",
    status: 1,
  });
  const [addingModel, setAddingModel] = useState(false);

  const [testModelCode, setTestModelCode] = useState("gpt-4o-mini");
  const [pinging, setPinging] = useState(false);
  const [pingResult, setPingResult] = useState<PingResult | null>(null);
  const [pingError, setPingError] = useState("");

  const [detectingModels, setDetectingModels] = useState(false);
  const [detectNotice, setDetectNotice] = useState("");

  // --- X 博主人设管理 ---
  const [personas, setPersonas] = useState<XPersonaItem[]>([]);
  const [personaForm, setPersonaForm] = useState({
    account_id: "default",
    persona_name: "",
    system_prompt: "",
    custom_model: "",
    temperature: 0.75,
  });
  const [savingPersona, setSavingPersona] = useState(false);

  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  // 加载数据
  const loadData = async () => {
    try {
      setError("");
      const [cfgRes, modelsRes, relaysRes, personasRes] = await Promise.all([
        apiClient<{ code: number; data: RelayConfig }>("/admin/config"),
        apiClient<{ code: number; data: ModelItem[] }>("/admin/models"),
        apiClient<{ code: number; data: RelayNode[] }>("/admin/relays"),
        apiClient<{ code: number; data: XPersonaItem[] }>("/x/personas").catch(() => ({ code: 200, data: [] })),
      ]);
      setRelayConfig(cfgRes.data);
      setApiKeyInput("");
      setModels(modelsRes.data || []);
      setRelayNodes(relaysRes.data || []);
      setPersonas(personasRes.data || []);
      const preferredModel = cfgRes.data.default_model || modelsRes.data?.[0]?.model_code || "";
      if (preferredModel) {
        setTestModelCode(preferredModel);
      }
    } catch (exc) {
      setError(errorText(exc));
    }
  };

  useEffect(() => {
    if (user.role === "ADMIN") {
      void loadData();
    }
  }, [user.role]);

  // 针对指定中转站卡片直接发起网络测速探测
  const handlePingRelayNode = async (node: RelayNode) => {
    setPingingRelayId(node.id);
    setTestModelCode(node.default_model);
    setPingError("");
    try {
      const res = await apiClient<{ code: number; message: string; data: PingResult }>(
        `/admin/relays/${node.id}/ping`,
        jsonBody({ test_model_code: node.default_model })
      );
      setRelayPingResults((prev) => ({
        ...prev,
        [node.id]: {
          latency: res.data.latency,
          status: "在线",
          sample: res.data.sample_response,
        },
      }));
      setPingResult(res.data);
    } catch (exc) {
      const err = errorText(exc);
      setRelayPingResults((prev) => ({
        ...prev,
        [node.id]: {
          latency: "超时/异常",
          status: "异常",
          sample: "",
          error: err,
        },
      }));
      setPingError(err);
    } finally {
      setPingingRelayId(null);
    }
  };

  // 弹窗内一键自动检测当前中转站可用模型
  const handleModalDetectModels = async () => {
    const rawUrl = (nodeForm.base_url || "").trim();
    if (!rawUrl) {
      setModalDetectNotice("❌ 请先输入 API 基础地址 (Base URL)");
      return;
    }
    if (!rawUrl.startsWith("http://") && !rawUrl.startsWith("https://")) {
      setModalDetectNotice("❌ Base URL 必须以 http:// 或 https:// 开头（例如 https://api.siliconflow.cn/v1），请勿输入中文名称！");
      return;
    }
    if (!nodeForm.api_key.trim() && !editingNodeId) {
      setModalDetectNotice("❌ 请先输入中转站 API Key 再进行模型检测");
      return;
    }
    setModalDetecting(true);
    setModalDetectNotice("");
    try {
      const res = await apiClient<{ code: number; message: string; data: { models: ModelItem[]; synced_count: number } }>(
        "/admin/models/fetch-remote",
        jsonBody({
          base_url: rawUrl,
          api_key: nodeForm.api_key,
          relay_id: editingNodeId,
          auto_sync_registry: true,
        })
      );
      const fetched = res.data?.models || [];
      if (fetched.length > 0) {
        setModalDetectedModels(fetched);
        setModalDetectNotice(`✅ 成功探测到 ${fetched.length} 个可用模型！已自动填入推荐模型`);
        const firstCode = fetched[0].model_code;
        const secondCode = fetched.length > 1 ? fetched[1].model_code : firstCode;
        setNodeForm((prev) => ({
          ...prev,
          default_model: firstCode,
          fallback_model: secondCode,
        }));
        const modelsRes = await apiClient<{ code: number; data: ModelItem[] }>("/admin/models");
        setModels(modelsRes.data || []);
      } else {
        setModalDetectNotice("⚠️ 未能探测到可用模型，请核实 API Key 与接口状态");
      }
    } catch (exc) {
      setModalDetectNotice(`❌ 检测失败: ${errorText(exc)}`);
    } finally {
      setModalDetecting(false);
    }
  };

  // 保存通道配置
  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanUrl = (relayConfig.base_url || "").trim();
    if (!cleanUrl.startsWith("http://") && !cleanUrl.startsWith("https://")) {
      alert("主通道 Base URL 必须以 http:// 或 https:// 开头（例如 https://api.openai.com/v1），请勿输入中文名称！");
      return;
    }
    setSavingConfig(true);
    setMessage("");
    setError("");
    try {
      await apiClient("/admin/config/update", jsonBody({
        base_url: cleanUrl,
        api_key: apiKeyInput,
        default_model: relayConfig.default_model,
        fallback_model: relayConfig.fallback_model,
        fallback_mode: relayConfig.fallback_mode || "CURRENT_RELAY",
        fallback_relay_id: relayConfig.fallback_relay_id ? Number(relayConfig.fallback_relay_id) : null,
        timeout: Number(relayConfig.timeout) || 15,
      }));
      setMessage("✅ 全局通道配置与应急降级策略已热更新，即时生效！");
      await loadData();
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setSavingConfig(false);
    }
  };

  // 一键自动检测/拉取中转站真实可用模型（如同 CC Switch）
  const handleDetectModels = async () => {
    const trimmedKey = apiKeyInput.trim();
    if (!trimmedKey && !relayConfig.has_api_key) {
      alert("请先填写中转站 API Key 再进行检测");
      return;
    }
    const cleanUrl = (relayConfig.base_url || "").trim();
    if (!cleanUrl.startsWith("http://") && !cleanUrl.startsWith("https://")) {
      alert("中转站 Base URL 必须以 http:// 或 https:// 开头，请勿输入中文名称！");
      return;
    }
    setDetectingModels(true);
    setDetectNotice("");
    setMessage("");
    setError("");
    try {
      const res = await apiClient<{ code: number; message: string; data: { models: ModelItem[]; synced_count: number } }>(
        "/admin/models/fetch-remote",
        jsonBody({
          base_url: cleanUrl,
          api_key: trimmedKey,
          auto_sync_registry: true,
        })
      );
      const fetched = res.data?.models || [];
      if (fetched.length > 0) {
        setDetectNotice(`✅ 成功探测到 ${fetched.length} 个可用模型！已自动写入可选候选列表与模型库`);
        const firstCode = fetched[0].model_code;
        setRelayConfig((prev) => ({
          ...prev,
          default_model: firstCode,
        }));
        setTestModelCode(firstCode);
        const modelsRes = await apiClient<{ code: number; data: ModelItem[] }>("/admin/models");
        setModels(modelsRes.data || []);
      } else {
        setDetectNotice("⚠️ 未能探测到可用模型，请检查 API Key");
      }
    } catch (exc) {
      setDetectNotice(`❌ 自动检测失败: ${errorText(exc)}`);
    } finally {
      setDetectingModels(false);
    }
  };

  // 切换全局主用中转站
  const handleActivateRelay = async (node: RelayNode) => {
    setSwitchingRelayId(node.id);
    setMessage("");
    setError("");
    try {
      const res = await apiClient<{ code: number; message: string; data: RelayNode }>(
        `/admin/relays/${node.id}/activate`,
        { method: "POST" }
      );
      setMessage(`✅ ${res.message || `已成功切换为主通道：[${node.name}]！`}`);
      await loadData();
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setSwitchingRelayId(null);
    }
  };

  // 打开新增节点弹窗
  const handleOpenAddModal = () => {
    setEditingNodeId(null);
    setModalDetectedModels([]);
    setModalDetectNotice("");
    setNodeForm({
      name: "",
      base_url: "",
      api_key: "",
      default_model: relayConfig.default_model || "gpt-4o-mini",
      fallback_model: relayConfig.fallback_model || "deepseek-chat",
      timeout: 15,
      enable_fallback: 1,
      priority: relayNodes.length,
    });
    setShowNodeModal(true);
  };

  // 打开编辑节点弹窗
  const handleOpenEditModal = (node: RelayNode) => {
    setEditingNodeId(node.id);
    setModalDetectedModels([]);
    setModalDetectNotice("");
    setNodeForm({
      name: node.name,
      base_url: node.base_url,
      api_key: "",
      default_model: node.default_model,
      fallback_model: node.fallback_model,
      timeout: node.timeout,
      enable_fallback: node.enable_fallback,
      priority: node.priority,
    });
    setShowNodeModal(true);
  };

  // 保存节点 (新增或修改)
  const handleSaveNode = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanUrl = (nodeForm.base_url || "").trim();
    if (!nodeForm.name || !cleanUrl) {
      alert("请完整填写中转站名称与 Base URL");
      return;
    }
    if (!cleanUrl.startsWith("http://") && !cleanUrl.startsWith("https://")) {
      alert("API 基础地址 (Base URL) 必须以 http:// 或 https:// 开头（例如 https://api.siliconflow.cn/v1），请勿将中转站名称填入此项！");
      return;
    }
    try {
      if (editingNodeId) {
        await apiClient(`/admin/relays/${editingNodeId}`, {
          ...jsonBody({
            name: nodeForm.name,
            base_url: cleanUrl,
            api_key: nodeForm.api_key,
            default_model: nodeForm.default_model,
            fallback_model: nodeForm.fallback_model,
            timeout: Number(nodeForm.timeout) || 15,
            enable_fallback: Number(nodeForm.enable_fallback),
            priority: Number(nodeForm.priority) || 0,
          }),
          method: "PUT",
        });
        setMessage(`✅ 中转站节点 [${nodeForm.name}] 已更新！`);
      } else {
        await apiClient("/admin/relays", jsonBody({
          name: nodeForm.name,
          base_url: cleanUrl,
          api_key: nodeForm.api_key,
          default_model: nodeForm.default_model,
          fallback_model: nodeForm.fallback_model,
          timeout: Number(nodeForm.timeout) || 15,
          enable_fallback: Number(nodeForm.enable_fallback),
          priority: Number(nodeForm.priority) || 0,
        }));
        setMessage(`✅ 新增中转站节点 [${nodeForm.name}] 成功！已加入中转站池`);
      }
      setShowNodeModal(false);
      setEditingNodeId(null);
      await loadData();
    } catch (exc) {
      setError(errorText(exc));
    }
  };

  // 删除节点
  const handleDeleteRelay = async (id: number, name: string) => {
    if (!window.confirm(`确定删除中转站节点 [${name}] 吗？`)) return;
    try {
      await apiClient(`/admin/relays/${id}`, { method: "DELETE" });
      setMessage(`✅ 中转站节点 [${name}] 已移除`);
      await loadData();
    } catch (exc) {
      setError(errorText(exc));
    }
  };

  // 测速测活
  const handlePingModel = async () => {
    if (!testModelCode) return;
    setPinging(true);
    setPingResult(null);
    setPingError("");
    try {
      const res = await apiClient<PingResult>("/admin/model/ping", jsonBody({
        test_model_code: testModelCode.trim(),
        base_url: relayConfig.base_url,
        api_key: apiKeyInput,
      }));
      setPingResult(res);
    } catch (exc) {
      setPingError(errorText(exc));
    } finally {
      setPinging(false);
    }
  };

  // 添加模型字典
  const handleAddModel = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newModel.model_code) return;
    try {
      await apiClient("/admin/models", jsonBody(newModel));
      setMessage(`✅ 成功添加模型 [${newModel.model_code}] 到字典库！`);
      setAddingModel(false);
      setNewModel({
        model_name: "",
        model_code: "",
        provider: "OpenAI",
        category: "日常高频破冰",
        status: 1,
      });
      await loadData();
    } catch (exc) {
      setError(errorText(exc));
    }
  };

  // 删除模型字典
  const handleDeleteModel = async (id: number) => {
    if (!window.confirm("确定删除该模型字典记录吗？")) return;
    try {
      await apiClient(`/admin/models/${id}`, { method: "DELETE" });
      await loadData();
    } catch (exc) {
      setError(errorText(exc));
    }
  };

  const handleSavePersona = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!personaForm.account_id.trim()) return;
    setSavingPersona(true);
    setMessage("");
    setError("");
    try {
      await apiClient("/x/personas", jsonBody({
        account_id: personaForm.account_id.trim(),
        persona_name: personaForm.persona_name.trim() || personaForm.account_id.trim(),
        system_prompt: personaForm.system_prompt.trim(),
        custom_model: personaForm.custom_model.trim(),
        temperature: Number(personaForm.temperature) || 0.75,
      }));
      setMessage(`✅ X 人设 [${personaForm.account_id.trim()}] 已保存并同步`);
      setPersonaForm({ account_id: "", persona_name: "", system_prompt: "", custom_model: "", temperature: 0.75 });
      await loadData();
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setSavingPersona(false);
    }
  };

  const handleDeletePersona = async (persona: XPersonaItem) => {
    if (!window.confirm(`确定删除人设 [${persona.account_id}] 吗？`)) return;
    try {
      await apiClient(`/x/personas/${persona.id}`, { method: "DELETE" });
      setMessage(`✅ X 人设 [${persona.account_id}] 已移除`);
      await loadData();
    } catch (exc) {
      setError(errorText(exc));
    }
  };

  // 获取其它可作为备选的中转站
  const otherRelays = relayNodes.filter((n) => n.is_active !== 1);

  if (user.role !== "ADMIN") {
    return (
      <div className="alert error" style={{ margin: "20px" }}>
        当前页面仅系统管理员可访问。
      </div>
    );
  }

  return (
    <div className="page-container" style={{ padding: "20px", maxWidth: "1280px", margin: "0 auto" }}>
      <div style={{ marginBottom: "16px" }}>
        <h1 style={{ fontSize: "24px", fontWeight: "bold", margin: "0 0 6px 0" }}>
          🌐 AI 通道网关与全局模型调度管理
        </h1>
        <p style={{ margin: 0, color: "#666", fontSize: "14px" }}>
          Web 后台专精于多中转站节点池维护、主通道一键切换、应急降级容灾调度与单模型在线测速（推特账号人设与聊天数据 100% 留存在本地客户端）。
        </p>
      </div>

      {message && (
        <div className="alert success" style={{ marginBottom: "16px", padding: "10px 14px", borderRadius: "6px" }}>
          {message}
        </div>
      )}
      {error && (
        <div className="alert error" style={{ marginBottom: "16px", padding: "10px 14px", borderRadius: "6px" }}>
          {error}
        </div>
      )}

      {/* 板块一：多中转站节点池 (支持添加多个中转站切换) */}
      <div className="card" style={{ background: "#fff", padding: "20px", borderRadius: "8px", border: "1px solid #e0e0e0", marginBottom: "20px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "14px", flexWrap: "wrap", gap: "10px" }}>
          <div>
            <h2 style={{ fontSize: "18px", margin: "0 0 4px 0" }}>
              🗂️ 中转站节点池 (可添加多个中转站切换)
            </h2>
            <span style={{ fontSize: "13px", color: "#666" }}>
              支持维护多个独立中转站，可随时一键切换主通道，或作为主通道故障时的多级应急降级备选链。
            </span>
          </div>
          <button
            type="button"
            className="primary"
            onClick={handleOpenAddModal}
            style={{ padding: "8px 16px", borderRadius: "6px", fontWeight: "bold", cursor: "pointer" }}
          >
            + 添加新中转站
          </button>
        </div>

        {relayNodes.length === 0 ? (
          <div style={{ padding: "20px", textAlign: "center", color: "#888", background: "#f9fafb", borderRadius: "6px" }}>
            暂未添加额外中转站，点击顶部按钮即可录入备选中转站。
          </div>
        ) : (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(350px, 1fr))", gap: "14px" }}>
            {relayNodes.map((node) => {
              const isPrimary = node.is_active === 1;
              return (
                <div
                  key={node.id}
                  style={{
                    border: isPrimary ? "2px solid #10b981" : "1px solid #e2e8f0",
                    background: isPrimary ? "#f0fdf4" : "#ffffff",
                    borderRadius: "8px",
                    padding: "16px",
                    display: "flex",
                    flexDirection: "column",
                    justifyContent: "space-between",
                    boxShadow: isPrimary ? "0 2px 6px rgba(16, 185, 129, 0.15)" : "none",
                  }}
                >
                  <div>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: "10px" }}>
                      <div>
                        <strong style={{ fontSize: "16px", color: "#1e293b" }}>{node.name}</strong>
                        <div style={{ marginTop: "4px", display: "flex", gap: "6px", flexWrap: "wrap" }}>
                          {isPrimary && (
                            <span style={{ background: "#10b981", color: "#fff", fontSize: "11px", padding: "2px 8px", borderRadius: "10px", fontWeight: "bold" }}>
                              🟢 当前主用通道
                            </span>
                          )}
                          {node.enable_fallback === 1 ? (
                            <span style={{ background: "#e0f2fe", color: "#0369a1", fontSize: "11px", padding: "2px 8px", borderRadius: "10px" }}>
                              🛡️ 纳入容灾链
                            </span>
                          ) : (
                            <span style={{ background: "#f1f5f9", color: "#64748b", fontSize: "11px", padding: "2px 8px", borderRadius: "10px" }}>
                              不作降级
                            </span>
                          )}
                        </div>
                      </div>
                      <div style={{ display: "flex", gap: "6px" }}>
                        <button
                          type="button"
                          className="secondary"
                          onClick={() => handleOpenEditModal(node)}
                          style={{ padding: "3px 8px", fontSize: "12px" }}
                          title="编辑"
                        >
                          编辑
                        </button>
                        {!isPrimary && (
                          <button
                            type="button"
                            onClick={() => handleDeleteRelay(node.id, node.name)}
                            style={{ padding: "3px 8px", fontSize: "12px", border: "1px solid #fecaca", background: "#fff", color: "#dc2626", borderRadius: "4px", cursor: "pointer" }}
                            title="删除"
                          >
                            删除
                          </button>
                        )}
                      </div>
                    </div>

                    <div style={{ fontSize: "12px", color: "#475569", lineHeight: "1.7" }}>
                      <div>
                        <span style={{ color: "#94a3b8" }}>Base URL:</span>{" "}
                        <code style={{ background: "#f1f5f9", padding: "2px 5px", borderRadius: "3px", color: "#0f172a" }}>{node.base_url}</code>
                      </div>
                      <div>
                        <span style={{ color: "#94a3b8" }}>API Key:</span>{" "}
                        <span>{node.api_key_masked || "(未设置)"}</span>
                      </div>
                      <div>
                        <span style={{ color: "#94a3b8" }}>默认主模型:</span>{" "}
                        <strong style={{ color: "#0f172a" }}>{node.default_model}</strong>
                      </div>
                      <div>
                        <span style={{ color: "#94a3b8" }}>应急备用模型:</span>{" "}
                        <span style={{ color: "#c65102", fontWeight: "bold" }}>{node.fallback_model}</span>
                      </div>
                      <div>
                        <span style={{ color: "#94a3b8" }}>超时限制:</span> {node.timeout} 秒
                      </div>
                    </div>
                  </div>

                  <div style={{ marginTop: "14px", paddingTop: "12px", borderTop: "1px solid #f1f5f9", display: "flex", gap: "8px" }}>
                    {!isPrimary ? (
                      <button
                        type="button"
                        className="primary"
                        disabled={switchingRelayId === node.id}
                        onClick={() => handleActivateRelay(node)}
                        style={{ flex: 1, padding: "6px 12px", fontSize: "13px", fontWeight: "bold" }}
                      >
                        {switchingRelayId === node.id ? "正在切换…" : "⭐ 切换为主通道"}
                      </button>
                    ) : (
                      <span style={{ flex: 1, textAlign: "center", fontSize: "12px", color: "#059669", fontWeight: "bold", padding: "6px 0" }}>
                        ✅ 正在主导全局调用
                      </span>
                    )}
                    <button
                      type="button"
                      className="secondary"
                      disabled={pingingRelayId === node.id}
                      onClick={() => handlePingRelayNode(node)}
                      style={{ padding: "6px 12px", fontSize: "12px", whiteSpace: "nowrap", cursor: "pointer" }}
                      title="直接对此中转站发起网络测速探测"
                    >
                      {pingingRelayId === node.id ? "⚡ 测速中…" : "⚡ 测速"}
                    </button>
                  </div>

                  {relayPingResults[node.id] && (
                    <div
                      style={{
                        marginTop: "10px",
                        padding: "8px 12px",
                        borderRadius: "6px",
                        fontSize: "12px",
                        background: relayPingResults[node.id].error ? "#fef2f2" : "#f0fdf4",
                        border: `1px solid ${relayPingResults[node.id].error ? "#fecaca" : "#bbf7d0"}`,
                        color: relayPingResults[node.id].error ? "#991b1b" : "#166534",
                      }}
                    >
                      {relayPingResults[node.id].error ? (
                        <div>❌ 测速异常: {relayPingResults[node.id].error}</div>
                      ) : (
                        <div>
                          🟢 <strong>延迟响应: {relayPingResults[node.id].latency}</strong>
                          <span style={{ marginLeft: "8px", color: "#374151" }}>
                            [采样: {relayPingResults[node.id].sample || "OK"}]
                          </span>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1.2fr 1fr", gap: "20px" }}>
        {/* 左侧：通道与降级设置 */}
        <div className="card" style={{ background: "#fff", padding: "20px", borderRadius: "8px", border: "1px solid #e0e0e0" }}>
          <h2 style={{ fontSize: "18px", marginTop: 0, marginBottom: "16px", borderBottom: "1px solid #eee", paddingBottom: "10px" }}>
            ⚙️ 当前主通道设置与容灾降级调度
          </h2>
          <form onSubmit={handleSaveConfig}>
            <div style={{ marginBottom: "14px" }}>
              <label style={{ display: "block", fontWeight: "bold", marginBottom: "6px", fontSize: "13px" }}>
                中转站 API 地址 (Base URL)
              </label>
              <input
                type="text"
                style={{ width: "100%", padding: "8px 12px", borderRadius: "4px", border: "1px solid #ccc" }}
                value={relayConfig.base_url}
                onChange={(e) => setRelayConfig({ ...relayConfig, base_url: e.target.value })}
                placeholder="https://api.your-relay.com/v1"
                required
              />
              <small style={{ color: "#888", display: "block", marginTop: "4px" }}>
                支持任意 OpenAI 兼容中转站网关（按实际填写，系统将如实保存不会强制追加 /v1）
              </small>
            </div>

            <div style={{ marginBottom: "14px" }}>
              <label style={{ display: "block", fontWeight: "bold", marginBottom: "6px", fontSize: "13px" }}>
                中转站 API Key
              </label>
              <div style={{ display: "flex", gap: "8px" }}>
                <input
                  type={showApiKey ? "text" : "password"}
                  style={{ flex: 1, padding: "8px 12px", borderRadius: "4px", border: "1px solid #ccc" }}
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  placeholder={
                    relayConfig.has_api_key
                      ? `已加密保存 (${relayConfig.api_key_masked || "****"})，留空则保持原密钥`
                      : "sk-xxxxxxxxxxxxxxxxxxxxxxxx"
                  }
                  required={!relayConfig.has_api_key}
                />
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowApiKey(!showApiKey)}
                  style={{ padding: "0 12px", whiteSpace: "nowrap" }}
                  disabled={!apiKeyInput}
                >
                  {showApiKey ? "隐藏" : "显示"}
                </button>
              </div>
              <small style={{ color: "#64748b", display: "block", marginTop: "4px" }}>
                密钥仅在服务端留存，浏览器不会回传明文 Key；仅需更换新密钥时填写。
              </small>
            </div>

            {/* 一键自动检测/拉取中转站可用模型 (如同 CC Switch) */}
            <div style={{ marginBottom: "16px", padding: "10px 14px", background: "#f8fafc", border: "1px solid #cbd5e1", borderRadius: "6px" }}>
              <div style={{ display: "flex", gap: "10px", alignItems: "center", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="secondary"
                  onClick={handleDetectModels}
                  disabled={detectingModels || (!apiKeyInput.trim() && !relayConfig.has_api_key)}
                  style={{
                    background: "#ecfdf5",
                    border: "1px solid #10b981",
                    color: "#047857",
                    fontWeight: "bold",
                    fontSize: "13px",
                    padding: "7px 14px",
                    borderRadius: "5px",
                    cursor: "pointer",
                  }}
                >
                  {detectingModels ? "🔍 正在自动检测拉取可用模型…" : "🔍 一键自动检测可用模型 (如 CC Switch)"}
                </button>
                <span style={{ fontSize: "12px", color: "#64748b" }}>
                  自动调用中转站 /v1/models 接口，拉取真实开通的模型并写入候选列表
                </span>
              </div>
              {detectNotice && (
                <div style={{ marginTop: "8px", fontSize: "12px", color: detectNotice.startsWith("❌") ? "#dc2626" : "#16a34a", fontWeight: "bold" }}>
                  {detectNotice}
                </div>
              )}
            </div>

            <div style={{ marginBottom: "14px" }}>
              <label style={{ display: "block", fontWeight: "bold", marginBottom: "6px", fontSize: "13px" }}>
                🎯 全局主调用默认模型
              </label>
              <input
                type="text"
                list="registered_models_list"
                style={{ width: "100%", padding: "8px 12px", borderRadius: "4px", border: "1px solid #ccc" }}
                value={relayConfig.default_model}
                onChange={(e) => setRelayConfig({ ...relayConfig, default_model: e.target.value })}
                placeholder="gpt-4o-mini"
                required
              />
              <small style={{ color: "#888", display: "block", marginTop: "4px" }}>
                未在本地单独绑定模型的账号默认使用此模型
              </small>
            </div>

            {/* 应急降级备用策略区块 */}
            <div style={{ marginBottom: "16px", padding: "14px", background: "#fff7ed", border: "1px solid #fed7aa", borderRadius: "6px" }}>
              <label style={{ display: "block", fontWeight: "bold", marginBottom: "8px", fontSize: "14px", color: "#c2410c" }}>
                🛡️ 应急降级备用策略 (Fallback & 容灾切换)
              </label>
              <div style={{ marginBottom: "10px" }}>
                <span style={{ fontSize: "12px", color: "#7c2d12", display: "block", marginBottom: "6px", fontWeight: "bold" }}>
                  降级备选来源机制：
                </span>
                <select
                  style={{ width: "100%", padding: "7px 10px", borderRadius: "4px", border: "1px solid #fdba74", background: "#fff" }}
                  value={relayConfig.fallback_mode || "CURRENT_RELAY"}
                  onChange={(e) => setRelayConfig({ ...relayConfig, fallback_mode: e.target.value as any })}
                >
                  <option value="CURRENT_RELAY">🔹 本中转站作为备用 (同主通道，仅切换备用模型)</option>
                  <option value="SPECIFIC_RELAY">🔹 指定其他备选中转站 (调用指定的独立中转站)</option>
                  <option value="MULTI_RELAY_CHAIN">🔹 多中转站级联容灾链 (主站故障时依次顺延重试)</option>
                </select>
              </div>

              {relayConfig.fallback_mode === "SPECIFIC_RELAY" && (
                <div style={{ marginBottom: "10px" }}>
                  <label style={{ display: "block", fontSize: "12px", fontWeight: "bold", color: "#7c2d12", marginBottom: "4px" }}>
                    指定备选中转站：
                  </label>
                  {otherRelays.length === 0 ? (
                    <div style={{ fontSize: "12px", color: "#b45309" }}>
                      ⚠️ 暂无可用的其他中转站，请在顶部【中转站节点池】中添加备用节点。
                    </div>
                  ) : (
                    <select
                      style={{ width: "100%", padding: "7px 10px", borderRadius: "4px", border: "1px solid #fdba74", background: "#fff" }}
                      value={relayConfig.fallback_relay_id || otherRelays[0].id}
                      onChange={(e) => setRelayConfig({ ...relayConfig, fallback_relay_id: Number(e.target.value) })}
                    >
                      {otherRelays.map((n) => (
                        <option key={n.id} value={n.id}>
                          {n.name} ({n.base_url}) - 备用模型: {n.fallback_model}
                        </option>
                      ))}
                    </select>
                  )}
                  <small style={{ color: "#9a3412", display: "block", marginTop: "4px", fontSize: "11px" }}>
                    主中转站超时或不可用时，系统自动切换至此独立备选中转站继续响应
                  </small>
                </div>
              )}

              {relayConfig.fallback_mode === "MULTI_RELAY_CHAIN" && (
                <div style={{ marginBottom: "10px", padding: "8px 12px", background: "#ffedd5", borderRadius: "4px", fontSize: "12px", color: "#7c2d12" }}>
                  <strong>容灾切换顺延链条：</strong>
                  <div style={{ marginTop: "4px", display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
                    <span style={{ background: "#fed7aa", padding: "2px 8px", borderRadius: "4px" }}>
                      1. 本站备用 ({relayConfig.fallback_model})
                    </span>
                    {relayNodes
                      .filter((n) => n.is_active !== 1 && n.enable_fallback === 1)
                      .map((n, idx) => (
                        <React.Fragment key={n.id}>
                          <span>➔</span>
                          <span style={{ background: "#fed7aa", padding: "2px 8px", borderRadius: "4px" }}>
                            {idx + 2}. {n.name} ({n.fallback_model})
                          </span>
                        </React.Fragment>
                      ))}
                  </div>
                  <small style={{ color: "#9a3412", display: "block", marginTop: "6px", fontSize: "11px" }}>
                    主站不可用时，自动按链条依次顺延切换重试各备用中转站，保障极高可用性
                  </small>
                </div>
              )}

              <div>
                <label style={{ display: "block", fontSize: "12px", fontWeight: "bold", color: "#7c2d12", marginBottom: "4px" }}>
                  应急降级备用模型代码 (Fallback Model)：
                </label>
                <input
                  type="text"
                  list="registered_models_list"
                  style={{ width: "100%", padding: "7px 10px", borderRadius: "4px", border: "1px solid #fdba74" }}
                  value={relayConfig.fallback_model}
                  onChange={(e) => setRelayConfig({ ...relayConfig, fallback_model: e.target.value })}
                  placeholder="deepseek-chat"
                  required
                />
                <small style={{ color: "#9a3412", display: "block", marginTop: "4px", fontSize: "11px" }}>
                  主模型遇报错、限流或不可用时秒级自动切入
                </small>
              </div>
            </div>

            <datalist id="registered_models_list">
              {models.map((m) => (
                <option key={m.id ? `id-${m.id}` : `code-${m.model_code}`} value={m.model_code}>
                  {m.model_name} ({m.provider})
                </option>
              ))}
            </datalist>

            <div style={{ marginBottom: "18px" }}>
              <label style={{ display: "block", fontWeight: "bold", marginBottom: "6px", fontSize: "13px" }}>
                请求超时时间 (秒)
              </label>
              <input
                type="number"
                min="5"
                max="120"
                style={{ width: "140px", padding: "8px 12px", borderRadius: "4px", border: "1px solid #ccc" }}
                value={relayConfig.timeout}
                onChange={(e) => setRelayConfig({ ...relayConfig, timeout: Number(e.target.value) })}
              />
            </div>

            <button type="submit" className="primary" disabled={savingConfig} style={{ width: "100%", padding: "10px" }}>
              {savingConfig ? "正在热更新配置…" : "💾 保存通道配置并热更新生效"}
            </button>
          </form>
        </div>

        {/* 右侧：单模型即时测速与字典库 */}
        <div className="card" style={{ background: "#fff", padding: "20px", borderRadius: "8px", border: "1px solid #e0e0e0" }}>
          <h2 style={{ fontSize: "18px", marginTop: 0, marginBottom: "16px", borderBottom: "1px solid #eee", paddingBottom: "10px" }}>
            ⚡ 单模型在线即时测速与测活
          </h2>
          <div style={{ marginBottom: "14px" }}>
            <label style={{ display: "block", fontWeight: "bold", marginBottom: "6px", fontSize: "13px" }}>
              输入或选择待测试模型代码
            </label>
            <div style={{ display: "flex", gap: "8px" }}>
              <input
                type="text"
                list="registered_models_list"
                style={{ flex: 1, padding: "8px 12px", borderRadius: "4px", border: "1px solid #ccc" }}
                value={testModelCode}
                onChange={(e) => setTestModelCode(e.target.value)}
                placeholder="例如: claude-3-5-sonnet-20241022"
              />
              <button
                type="button"
                className="primary"
                onClick={handlePingModel}
                disabled={pinging || !testModelCode}
                style={{ padding: "8px 16px", whiteSpace: "nowrap" }}
              >
                {pinging ? "测速中…" : "Ping 测试"}
              </button>
            </div>
          </div>

          {pingResult && (
            <div style={{ background: "#f0fdf4", border: "1px solid #bbf7d0", padding: "12px", borderRadius: "6px", marginTop: "12px" }}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "6px" }}>
                <span style={{ fontWeight: "bold", color: "#166534" }}>🟢 状态: 在线正常 (Online)</span>
                <span style={{ fontWeight: "bold", color: "#15803d" }}>延迟: {pingResult.latency}</span>
              </div>
              <div style={{ fontSize: "12px", color: "#4b5563" }}>
                <strong>测试模型:</strong> {pingResult.model_tested}
              </div>
              <div style={{ fontSize: "12px", color: "#4b5563", marginTop: "4px" }}>
                <strong>响应样例:</strong> {pingResult.sample_response || "(空)"}
              </div>
            </div>
          )}

          {pingError && (
            <div style={{ background: "#fef2f2", border: "1px solid #fecaca", padding: "12px", borderRadius: "6px", marginTop: "12px", color: "#991b1b", fontSize: "13px" }}>
              ❌ <strong>调用失败:</strong> {pingError}
            </div>
          )}

          {/* 模型字典列表 */}
          <div style={{ marginTop: "20px" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
              <h3 style={{ fontSize: "14px", fontWeight: "bold", margin: 0 }}>📚 全局可用模型字典库</h3>
              <button
                className="secondary"
                onClick={() => setAddingModel(!addingModel)}
                style={{ fontSize: "12px", padding: "4px 8px" }}
              >
                {addingModel ? "取消添加" : "+ 录入新模型"}
              </button>
            </div>

            {addingModel && (
              <form onSubmit={handleAddModel} style={{ background: "#f9fafb", padding: "12px", borderRadius: "6px", marginBottom: "12px", border: "1px solid #eee" }}>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px", marginBottom: "8px" }}>
                  <input
                    placeholder="展示名称 (如 Claude 3.7)"
                    value={newModel.model_name}
                    onChange={(e) => setNewModel({ ...newModel, model_name: e.target.value })}
                    required
                    style={{ padding: "6px", fontSize: "12px" }}
                  />
                  <input
                    placeholder="模型代码 (如 claude-3-7-sonnet)"
                    value={newModel.model_code}
                    onChange={(e) => setNewModel({ ...newModel, model_code: e.target.value })}
                    required
                    style={{ padding: "6px", fontSize: "12px" }}
                  />
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px", marginBottom: "8px" }}>
                  <input
                    placeholder="厂商归属 (如 Anthropic)"
                    value={newModel.provider}
                    onChange={(e) => setNewModel({ ...newModel, provider: e.target.value })}
                    style={{ padding: "6px", fontSize: "12px" }}
                  />
                  <input
                    placeholder="推荐场景 (如 高价值大号)"
                    value={newModel.category}
                    onChange={(e) => setNewModel({ ...newModel, category: e.target.value })}
                    style={{ padding: "6px", fontSize: "12px" }}
                  />
                </div>
                <button type="submit" className="primary" style={{ width: "100%", padding: "6px", fontSize: "12px" }}>
                  确认录入字典
                </button>
              </form>
            )}

            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "12px" }}>
              <thead>
                <tr style={{ background: "#f3f4f6", textAlign: "left" }}>
                  <th style={{ padding: "6px" }}>模型代码</th>
                  <th style={{ padding: "6px" }}>厂商</th>
                  <th style={{ padding: "6px" }}>推荐场景</th>
                  <th style={{ padding: "6px", width: "40px" }}>操作</th>
                </tr>
              </thead>
              <tbody>
                {models.map((m) => (
                  <tr key={m.id ? `id-${m.id}` : `code-${m.model_code}`} style={{ borderBottom: "1px solid #eee" }}>
                    <td style={{ padding: "6px", fontWeight: "bold" }}>
                      <a
                        href="#ping"
                        onClick={(e) => {
                          e.preventDefault();
                          setTestModelCode(m.model_code);
                        }}
                        style={{ color: "#2563eb", textDecoration: "none" }}
                        title="点击填入测速框"
                      >
                        {m.model_code}
                      </a>
                    </td>
                    <td style={{ padding: "6px" }}>{m.provider}</td>
                    <td style={{ padding: "6px", color: "#6b7280" }}>{m.category}</td>
                    <td style={{ padding: "6px" }}>
                      {m.id ? (
                        <button
                          onClick={() => handleDeleteModel(m.id)}
                          style={{ border: "none", background: "none", color: "#ef4444", cursor: "pointer", fontSize: "14px" }}
                          title="删除"
                        >
                          ×
                        </button>
                      ) : (
                        <span style={{ color: "#9ca3af", fontSize: "12px" }}>-</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* 板块三：X 博主人设管理（支持与桌面控制端双向同步） */}
      <div className="card" style={{ background: "#fff", padding: "20px", borderRadius: "8px", border: "1px solid #e0e0e0", marginTop: "20px" }}>
        <div style={{ marginBottom: "14px" }}>
          <h2 style={{ fontSize: "18px", margin: "0 0 4px 0" }}>🎭 X 账号 AI 人设库（云端集中配置）</h2>
          <span style={{ fontSize: "13px", color: "#666" }}>
            account_id 为 default 表示全局兜底人设；也可按具体 Profile ID 或 X 用户名单独定制人设、模型与温度。
          </span>
        </div>

        <form onSubmit={handleSavePersona} style={{ display: "grid", gap: "12px", marginBottom: "16px", background: "#f8fafc", padding: "14px", borderRadius: "6px", border: "1px solid #e2e8f0" }}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 120px", gap: "10px" }}>
            <label>
              Account / Profile ID *
              <input
                type="text"
                value={personaForm.account_id}
                onChange={(e) => setPersonaForm({ ...personaForm, account_id: e.target.value })}
                placeholder="default 或 profile_id"
                required
              />
            </label>
            <label>
              人设名称
              <input
                type="text"
                value={personaForm.persona_name}
                onChange={(e) => setPersonaForm({ ...personaForm, persona_name: e.target.value })}
                placeholder="例如：东京咖啡日常博主"
              />
            </label>
            <label>
              专属模型（留空跟随全局）
              <input
                type="text"
                list="registered_models_list"
                value={personaForm.custom_model}
                onChange={(e) => setPersonaForm({ ...personaForm, custom_model: e.target.value })}
                placeholder="例如：gpt-4o-mini"
              />
            </label>
            <label>
              温度 (0-1.5)
              <input
                type="number"
                step="0.05"
                min="0"
                max="1.5"
                value={personaForm.temperature}
                onChange={(e) => setPersonaForm({ ...personaForm, temperature: Number(e.target.value) })}
              />
            </label>
          </div>
          <label>
            人设 System Prompt
            <textarea
              rows={2}
              value={personaForm.system_prompt}
              onChange={(e) => setPersonaForm({ ...personaForm, system_prompt: e.target.value })}
              placeholder="描述人设身份、说话语气、禁忌（严禁敬语/客服腔等）..."
            />
          </label>
          <div>
            <button type="submit" className="primary" disabled={savingPersona}>
              {savingPersona ? "保存中…" : "保存 / 更新人设"}
            </button>
          </div>
        </form>

        {personas.length === 0 ? (
          <div className="empty">暂未配置云端 X 人设，客户端将默认使用本地人设模板。</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Account / Profile ID</th>
                  <th>人设名称</th>
                  <th>模型</th>
                  <th>温度</th>
                  <th>人设提示词</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {personas.map((p) => (
                  <tr key={p.id}>
                    <td className="mono">{p.account_id}</td>
                    <td>{p.persona_name || "—"}</td>
                    <td className="mono">{p.custom_model || "跟随全局"}</td>
                    <td>{p.temperature}</td>
                    <td style={{ maxWidth: "340px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={p.system_prompt}>
                      {p.system_prompt || "—"}
                    </td>
                    <td>
                      <div className="row-actions nowrap">
                        <button
                          type="button"
                          onClick={() =>
                            setPersonaForm({
                              account_id: p.account_id,
                              persona_name: p.persona_name || "",
                              system_prompt: p.system_prompt || "",
                              custom_model: p.custom_model || "",
                              temperature: p.temperature ?? 0.75,
                            })
                          }
                        >
                          编辑
                        </button>
                        <button type="button" className="danger-button" onClick={() => void handleDeletePersona(p)}>
                          删除
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 弹窗：添加或编辑中转站节点 */}
      {showNodeModal && (
        <div
          style={{
            position: "fixed",
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            background: "rgba(0,0,0,0.45)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 1000,
          }}
        >
          <div
            style={{
              background: "#fff",
              borderRadius: "8px",
              padding: "24px",
              width: "520px",
              maxWidth: "92vw",
              boxShadow: "0 10px 25px rgba(0,0,0,0.2)",
            }}
          >
            <h3 style={{ marginTop: 0, marginBottom: "16px", fontSize: "18px" }}>
              {editingNodeId ? "✏️ 编辑中转站节点" : "➕ 添加新中转站节点"}
            </h3>
            <form onSubmit={handleSaveNode}>
              <div style={{ marginBottom: "12px" }}>
                <label style={{ display: "block", fontSize: "13px", fontWeight: "bold", marginBottom: "4px" }}>
                  中转站名称
                </label>
                <input
                  type="text"
                  style={{ width: "100%", padding: "7px 10px", borderRadius: "4px", border: "1px solid #ccc" }}
                  placeholder="例如: 备用站 - 硅基流动"
                  value={nodeForm.name}
                  onChange={(e) => setNodeForm({ ...nodeForm, name: e.target.value })}
                  required
                />
              </div>

              <div style={{ marginBottom: "12px" }}>
                <label style={{ display: "block", fontSize: "13px", fontWeight: "bold", marginBottom: "4px" }}>
                  API 基础地址 (Base URL)
                </label>
                <input
                  type="text"
                  style={{
                    width: "100%",
                    padding: "7px 10px",
                    borderRadius: "4px",
                    border:
                      nodeForm.base_url &&
                      !nodeForm.base_url.startsWith("http://") &&
                      !nodeForm.base_url.startsWith("https://")
                        ? "1px solid #dc2626"
                        : "1px solid #ccc",
                  }}
                  placeholder="https://api.siliconflow.cn/v1"
                  value={nodeForm.base_url}
                  onChange={(e) => setNodeForm({ ...nodeForm, base_url: e.target.value })}
                  required
                />
                {nodeForm.base_url &&
                  !nodeForm.base_url.startsWith("http://") &&
                  !nodeForm.base_url.startsWith("https://") && (
                    <span style={{ color: "#dc2626", fontSize: "12px", display: "block", marginTop: "4px" }}>
                      ⚠️ 基础地址必须以 http:// 或 https:// 开头（例如 https://api.siliconflow.cn/v1），请勿将中转站名称填入此项！
                    </span>
                  )}
                <small style={{ color: "#888", display: "block", marginTop: "4px" }}>
                  支持任意 OpenAI 兼容中转站接口（按实际填写，系统将如实保存不会强制追加 /v1）
                </small>
              </div>

              <div style={{ marginBottom: "12px" }}>
                <label style={{ display: "block", fontSize: "13px", fontWeight: "bold", marginBottom: "4px" }}>
                  API Key {editingNodeId && <span style={{ color: "#888", fontWeight: "normal" }}>(留空则保持原密钥)</span>}
                </label>
                <input
                  type="password"
                  style={{ width: "100%", padding: "7px 10px", borderRadius: "4px", border: "1px solid #ccc" }}
                  placeholder="sk-xxxxxxxxxxxxxxxxxxxxxxxx"
                  value={nodeForm.api_key}
                  onChange={(e) => setNodeForm({ ...nodeForm, api_key: e.target.value })}
                  required={!editingNodeId}
                />
              </div>

              {/* 弹窗内部：一键自动检测此中转站可用模型 */}
              <div style={{ marginBottom: "14px", padding: "10px", background: "#f8fafc", border: "1px solid #cbd5e1", borderRadius: "6px" }}>
                <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="secondary"
                    onClick={handleModalDetectModels}
                    disabled={modalDetecting || (!nodeForm.api_key && !editingNodeId)}
                    style={{
                      background: "#ecfdf5",
                      border: "1px solid #10b981",
                      color: "#047857",
                      fontWeight: "bold",
                      fontSize: "12px",
                      padding: "6px 12px",
                      borderRadius: "5px",
                      cursor: "pointer",
                    }}
                  >
                    {modalDetecting ? "🔍 正在自动检测可用模型…" : "🔍 一键自动检测此中转站可用模型"}
                  </button>
                  <span style={{ fontSize: "11px", color: "#64748b" }}>
                    自动探测当前中转站真实可用的模型列表
                  </span>
                </div>
                {modalDetectNotice && (
                  <div
                    style={{
                      marginTop: "6px",
                      fontSize: "12px",
                      color: modalDetectNotice.startsWith("❌") ? "#dc2626" : "#16a34a",
                      fontWeight: "bold",
                    }}
                  >
                    {modalDetectNotice}
                  </div>
                )}
                {modalDetectedModels.length > 0 && (
                  <div style={{ marginTop: "8px", paddingTop: "8px", borderTop: "1px dashed #cbd5e1" }}>
                    <span style={{ fontSize: "11px", color: "#1e40af", fontWeight: "bold", display: "block", marginBottom: "4px" }}>
                      ✨ 已从该站探测到 {modalDetectedModels.length} 个模型，点击即可快速填入主模型：
                    </span>
                    <div style={{ display: "flex", gap: "5px", flexWrap: "wrap", maxHeight: "90px", overflowY: "auto" }}>
                      {modalDetectedModels.slice(0, 16).map((m) => (
                        <button
                          key={m.model_code}
                          type="button"
                          onClick={() => setNodeForm({ ...nodeForm, default_model: m.model_code })}
                          style={{
                            fontSize: "11px",
                            padding: "2px 6px",
                            borderRadius: "4px",
                            border: nodeForm.default_model === m.model_code ? "1px solid #2563eb" : "1px solid #cbd5e1",
                            background: nodeForm.default_model === m.model_code ? "#dbeafe" : "#fff",
                            color: nodeForm.default_model === m.model_code ? "#1d4ed8" : "#334155",
                            cursor: "pointer",
                          }}
                        >
                          {m.model_code}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px", marginBottom: "12px" }}>
                <div>
                  <label style={{ display: "block", fontSize: "13px", fontWeight: "bold", marginBottom: "4px" }}>
                    默认主模型
                  </label>
                  <input
                    type="text"
                    list="registered_models_list"
                    style={{ width: "100%", padding: "7px 10px", borderRadius: "4px", border: "1px solid #ccc" }}
                    placeholder="gpt-4o-mini"
                    value={nodeForm.default_model}
                    onChange={(e) => setNodeForm({ ...nodeForm, default_model: e.target.value })}
                    required
                  />
                </div>
                <div>
                  <label style={{ display: "block", fontSize: "13px", fontWeight: "bold", marginBottom: "4px", color: "#c2410c" }}>
                    应急备用模型
                  </label>
                  <input
                    type="text"
                    list="registered_models_list"
                    style={{ width: "100%", padding: "7px 10px", borderRadius: "4px", border: "1px solid #ccc" }}
                    placeholder="deepseek-chat"
                    value={nodeForm.fallback_model}
                    onChange={(e) => setNodeForm({ ...nodeForm, fallback_model: e.target.value })}
                    required
                  />
                </div>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px", marginBottom: "16px" }}>
                <div>
                  <label style={{ display: "block", fontSize: "13px", fontWeight: "bold", marginBottom: "4px" }}>
                    超时时间 (秒)
                  </label>
                  <input
                    type="number"
                    min="5"
                    max="120"
                    style={{ width: "100%", padding: "7px 10px", borderRadius: "4px", border: "1px solid #ccc" }}
                    value={nodeForm.timeout}
                    onChange={(e) => setNodeForm({ ...nodeForm, timeout: Number(e.target.value) })}
                  />
                </div>
                <div>
                  <label style={{ display: "block", fontSize: "13px", fontWeight: "bold", marginBottom: "4px" }}>
                    纳入应急降级链
                  </label>
                  <select
                    style={{ width: "100%", padding: "7px 10px", borderRadius: "4px", border: "1px solid #ccc" }}
                    value={nodeForm.enable_fallback}
                    onChange={(e) => setNodeForm({ ...nodeForm, enable_fallback: Number(e.target.value) })}
                  >
                    <option value={1}>是 (纳入容灾切换)</option>
                    <option value={0}>否 (仅供手动切换)</option>
                  </select>
                </div>
              </div>

              <div style={{ display: "flex", justifyContent: "flex-end", gap: "10px" }}>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowNodeModal(false)}
                  style={{ padding: "8px 16px" }}
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="primary"
                  style={{ padding: "8px 20px" }}
                >
                  保存中转站节点
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

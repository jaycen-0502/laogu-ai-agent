# -*- coding: utf-8 -*-
"""
老谷控制中心 - 动态智能模型调度路由引擎服务
支持：
1. 运行时配置热加载 (RUNTIME_CONFIG) 与数据库持久化
2. 全局模型库字典管理与开机自动初始化推荐模型
3. 单模型即时测速/测活 (Ping)
4. 三级模型路由策略（账号专属 -> 场景专属 -> 全局默认）
5. 容灾自动降级兜底调用 (Fallback Recovery)
"""
from __future__ import annotations

import logging
import time
from typing import Any, Optional

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .models import AIModelRegistry, AIRelayConfig, AIRelayNode, XAccountPersona, now

LOGGER = logging.getLogger("laogu.server.ai_routing")

# ================= 1. 运行时热加载配置 =================
RUNTIME_CONFIG: dict[str, Any] = {
    "base_url": "https://api.openai.com/v1",
    "api_key": "",
    "default_model": "gpt-4o-mini",
    "fallback_model": "deepseek-chat",
    "fallback_mode": "CURRENT_RELAY",  # CURRENT_RELAY | SPECIFIC_RELAY | MULTI_RELAY_CHAIN
    "fallback_relay_id": None,
    "timeout": 15,
    "active_relay_id": None,
    "relay_nodes_cache": [],
}

DEFAULT_PRESET_MODELS = [
    {
        "model_name": "Claude 3.5 Sonnet (最新版)",
        "model_code": "claude-3-5-sonnet-20241022",
        "provider": "Anthropic",
        "category": "高价值深度聊客",
        "status": 1,
    },
    {
        "model_name": "GPT-4o Mini (经济快速)",
        "model_code": "gpt-4o-mini",
        "provider": "OpenAI",
        "category": "日常高频破冰",
        "status": 1,
    },
    {
        "model_name": "GPT-4o (旗舰全能)",
        "model_code": "gpt-4o",
        "provider": "OpenAI",
        "category": "复杂意图理解",
        "status": 1,
    },
    {
        "model_name": "DeepSeek V3 (Chat)",
        "model_code": "deepseek-chat",
        "provider": "DeepSeek",
        "category": "超高性价比接话",
        "status": 1,
    },
    {
        "model_name": "DeepSeek R1 (深度思考)",
        "model_code": "deepseek-reasoner",
        "provider": "DeepSeek",
        "category": "复杂逻辑研判",
        "status": 1,
    },
    {
        "model_name": "Claude 3.5 Haiku",
        "model_code": "claude-3-5-haiku-20241022",
        "provider": "Anthropic",
        "category": "极速日常打招呼",
        "status": 1,
    },
]


def normalize_base_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if not url:
        return "https://api.openai.com/v1"
    if not (url.startswith("http://") or url.startswith("https://")):
        if "." in url and not any(ord(c) > 127 for c in url):
            url = f"https://{url}"
        else:
            raise ValueError(f"Base URL [{url}] 无效，必须为以 https:// 或 http:// 开头的合法网络网址 (例如: https://api.openai.com/v1)")
    return url


def refresh_runtime_nodes_cache(db: Session) -> list[dict[str, Any]]:
    """刷新内存中的中转站节点缓存"""
    try:
        nodes = db.execute(select(AIRelayNode).order_by(AIRelayNode.priority.asc(), AIRelayNode.id.asc())).scalars().all()
        cached = []
        for n in nodes:
            cached.append({
                "id": n.id,
                "name": n.name,
                "base_url": n.base_url,
                "api_key": n.api_key,
                "default_model": n.default_model,
                "fallback_model": n.fallback_model,
                "timeout": n.timeout,
                "is_active": n.is_active,
                "enable_fallback": n.enable_fallback,
                "priority": n.priority,
            })
        RUNTIME_CONFIG["relay_nodes_cache"] = cached
        return cached
    except Exception as exc:
        LOGGER.warning("刷新中转站缓存异常: %s", exc)
        return RUNTIME_CONFIG.get("relay_nodes_cache") or []


def sync_active_node_to_runtime(db: Session, node: AIRelayNode) -> None:
    """将指定主中转站节点同步至全局配置与内存"""
    relay_cfg = db.execute(select(AIRelayConfig).order_by(AIRelayConfig.id.asc())).scalars().first()
    if not relay_cfg:
        relay_cfg = AIRelayConfig(
            base_url=node.base_url,
            api_key=node.api_key,
            default_model=node.default_model,
            fallback_model=node.fallback_model,
            timeout=node.timeout,
            fallback_mode=RUNTIME_CONFIG.get("fallback_mode", "CURRENT_RELAY"),
            fallback_relay_id=RUNTIME_CONFIG.get("fallback_relay_id"),
            updated_at=now(),
        )
        db.add(relay_cfg)
    else:
        relay_cfg.base_url = node.base_url
        relay_cfg.api_key = node.api_key
        relay_cfg.default_model = node.default_model
        relay_cfg.fallback_model = node.fallback_model
        relay_cfg.timeout = node.timeout
        relay_cfg.updated_at = now()
    db.commit()

    RUNTIME_CONFIG["base_url"] = normalize_base_url(node.base_url)
    RUNTIME_CONFIG["api_key"] = node.api_key or ""
    RUNTIME_CONFIG["default_model"] = node.default_model or "gpt-4o-mini"
    RUNTIME_CONFIG["fallback_model"] = node.fallback_model or "deepseek-chat"
    RUNTIME_CONFIG["timeout"] = node.timeout or 15
    RUNTIME_CONFIG["active_relay_id"] = node.id


def init_routing_defaults(db: Session) -> None:
    """初始化数据库默认配置、中转站节点表与内置模型库字典"""
    try:
        # 1. 确保表结构与字段存在
        try:
            from .database import Base
            bind = db.get_bind()
            Base.metadata.create_all(bind, tables=[AIRelayNode.__table__])
            dialect_name = bind.dialect.name
            if dialect_name == "postgresql":
                db.execute(text("ALTER TABLE ai_relay_config ADD COLUMN IF NOT EXISTS fallback_mode VARCHAR(40) DEFAULT 'CURRENT_RELAY'"))
                db.execute(text("ALTER TABLE ai_relay_config ADD COLUMN IF NOT EXISTS fallback_relay_id INTEGER DEFAULT NULL"))
                db.commit()
            else:
                for col_sql in [
                    "ALTER TABLE ai_relay_config ADD COLUMN fallback_mode VARCHAR(40) DEFAULT 'CURRENT_RELAY'",
                    "ALTER TABLE ai_relay_config ADD COLUMN fallback_relay_id INTEGER DEFAULT NULL",
                ]:
                    try:
                        db.execute(text(col_sql))
                        db.commit()
                    except Exception:
                        db.rollback()
        except Exception as ddl_err:
            db.rollback()
            LOGGER.debug("DDL 初始化或检查: %s", ddl_err)

        # 2. 初始化全局通道配置
        relay_cfg = db.execute(select(AIRelayConfig).order_by(AIRelayConfig.id.asc())).scalars().first()
        if not relay_cfg:
            relay_cfg = AIRelayConfig(
                base_url=RUNTIME_CONFIG["base_url"],
                api_key=RUNTIME_CONFIG["api_key"],
                default_model=RUNTIME_CONFIG["default_model"],
                fallback_model=RUNTIME_CONFIG["fallback_model"],
                fallback_mode=RUNTIME_CONFIG.get("fallback_mode", "CURRENT_RELAY"),
                fallback_relay_id=RUNTIME_CONFIG.get("fallback_relay_id"),
                timeout=RUNTIME_CONFIG["timeout"],
                updated_at=now(),
            )
            db.add(relay_cfg)
            db.commit()
            db.refresh(relay_cfg)
        else:
            RUNTIME_CONFIG["base_url"] = normalize_base_url(relay_cfg.base_url)
            RUNTIME_CONFIG["api_key"] = relay_cfg.api_key or ""
            RUNTIME_CONFIG["default_model"] = relay_cfg.default_model or "gpt-4o-mini"
            RUNTIME_CONFIG["fallback_model"] = relay_cfg.fallback_model or "deepseek-chat"
            RUNTIME_CONFIG["fallback_mode"] = getattr(relay_cfg, "fallback_mode", None) or "CURRENT_RELAY"
            RUNTIME_CONFIG["fallback_relay_id"] = getattr(relay_cfg, "fallback_relay_id", None)
            RUNTIME_CONFIG["timeout"] = relay_cfg.timeout or 15

        # 3. 初始化中转站多节点表 (若空则根据现有配置填入首个主节点)
        existing_nodes = db.execute(select(AIRelayNode).order_by(AIRelayNode.id.asc())).scalars().all()
        if not existing_nodes:
            primary_node = AIRelayNode(
                name="主通道中转站",
                base_url=RUNTIME_CONFIG["base_url"],
                api_key=RUNTIME_CONFIG["api_key"],
                default_model=RUNTIME_CONFIG["default_model"],
                fallback_model=RUNTIME_CONFIG["fallback_model"],
                timeout=RUNTIME_CONFIG["timeout"],
                is_active=1,
                enable_fallback=1,
                priority=0,
                created_at=now(),
                updated_at=now(),
            )
            db.add(primary_node)
            db.commit()
            db.refresh(primary_node)
            RUNTIME_CONFIG["active_relay_id"] = primary_node.id
        else:
            active_node = next((n for n in existing_nodes if n.is_active == 1), None)
            if not active_node:
                existing_nodes[0].is_active = 1
                db.commit()
                active_node = existing_nodes[0]
            RUNTIME_CONFIG["active_relay_id"] = active_node.id

        refresh_runtime_nodes_cache(db)

        # 4. 初始化模型库预设
        existing_codes = set(db.execute(select(AIModelRegistry.model_code)).scalars().all())
        added = False
        for preset in DEFAULT_PRESET_MODELS:
            if preset["model_code"] not in existing_codes:
                item = AIModelRegistry(
                    model_name=preset["model_name"],
                    model_code=preset["model_code"],
                    provider=preset["provider"],
                    category=preset["category"],
                    status=preset["status"],
                    created_at=now(),
                )
                db.add(item)
                added = True
        if added:
            db.commit()
    except Exception as e:
        db.rollback()
        LOGGER.warning("初始化模型路由与字典异常: %s", e)


def _is_masked_secret(value: Optional[str]) -> bool:
    raw = str(value or "").strip()
    return bool(raw.startswith("****") and len(raw) <= 16)


def _resolve_updated_api_key(incoming: Optional[str], existing: Optional[str]) -> str:
    raw = str(incoming or "").strip()
    if not raw or _is_masked_secret(raw):
        return str(existing or "").strip()
    return raw


def sanitize_relay_config_response(cfg: dict[str, Any]) -> dict[str, Any]:
    """Strip plaintext upstream api_key before sending relay config to browsers."""
    raw_key = str(cfg.get("api_key") or "").strip()
    masked = f"****{raw_key[-4:]}" if len(raw_key) >= 4 else ("已配置" if raw_key else "")
    return {
        "base_url": cfg.get("base_url") or "",
        "api_key_masked": masked,
        "has_api_key": bool(raw_key),
        "default_model": cfg.get("default_model") or "gpt-4o-mini",
        "fallback_model": cfg.get("fallback_model") or "deepseek-chat",
        "fallback_mode": cfg.get("fallback_mode", "CURRENT_RELAY"),
        "fallback_relay_id": cfg.get("fallback_relay_id"),
        "active_relay_id": cfg.get("active_relay_id"),
        "timeout": cfg.get("timeout", 15),
    }


def update_runtime_config_db(
    db: Session,
    base_url: str,
    api_key: Optional[str],
    default_model: str,
    fallback_model: str = "deepseek-chat",
    fallback_mode: str = "CURRENT_RELAY",
    fallback_relay_id: Optional[int] = None,
    timeout: int = 15,
) -> dict[str, Any]:
    """热更新全局通道配置并同步持久化至数据库"""
    clean_url = normalize_base_url(base_url)
    relay_cfg = db.execute(select(AIRelayConfig).order_by(AIRelayConfig.id.asc())).scalars().first()
    active_node = db.execute(select(AIRelayNode).where(AIRelayNode.is_active == 1)).scalars().first()
    existing_key = (relay_cfg.api_key if relay_cfg else "") or (active_node.api_key if active_node else "") or RUNTIME_CONFIG.get("api_key", "")
    resolved_key = _resolve_updated_api_key(api_key, existing_key)

    if not relay_cfg:
        relay_cfg = AIRelayConfig(
            base_url=clean_url,
            api_key=resolved_key,
            default_model=default_model,
            fallback_model=fallback_model or "deepseek-chat",
            fallback_mode=fallback_mode or "CURRENT_RELAY",
            fallback_relay_id=fallback_relay_id,
            timeout=timeout,
            updated_at=now(),
        )
        db.add(relay_cfg)
    else:
        relay_cfg.base_url = clean_url
        relay_cfg.api_key = resolved_key
        relay_cfg.default_model = default_model
        relay_cfg.fallback_model = fallback_model or "deepseek-chat"
        relay_cfg.fallback_mode = fallback_mode or "CURRENT_RELAY"
        relay_cfg.fallback_relay_id = fallback_relay_id
        relay_cfg.timeout = timeout
        relay_cfg.updated_at = now()

    # 同步回当前活跃节点
    if active_node:
        active_node.base_url = clean_url
        if resolved_key:
            active_node.api_key = resolved_key
        active_node.default_model = default_model
        active_node.fallback_model = fallback_model or "deepseek-chat"
        active_node.timeout = timeout
        active_node.updated_at = now()

    db.commit()

    # 热更新内存
    RUNTIME_CONFIG["base_url"] = clean_url
    RUNTIME_CONFIG["api_key"] = resolved_key
    RUNTIME_CONFIG["default_model"] = default_model
    RUNTIME_CONFIG["fallback_model"] = fallback_model or "deepseek-chat"
    RUNTIME_CONFIG["fallback_mode"] = fallback_mode or "CURRENT_RELAY"
    RUNTIME_CONFIG["fallback_relay_id"] = fallback_relay_id
    RUNTIME_CONFIG["timeout"] = timeout
    if active_node:
        RUNTIME_CONFIG["active_relay_id"] = active_node.id
    refresh_runtime_nodes_cache(db)
    return sanitize_relay_config_response(RUNTIME_CONFIG)


def _serialize_relay_node(node: AIRelayNode) -> dict[str, Any]:
    """Unified masked serialization for relay pool entries (never exposes plaintext api_key)."""
    raw_key = node.api_key or ""
    masked = f"****{raw_key[-4:]}" if len(raw_key) >= 4 else ("已配置" if raw_key else "")
    return {
        "id": node.id,
        "name": node.name,
        "base_url": node.base_url,
        "api_key_masked": masked,
        "has_api_key": bool(raw_key),
        "default_model": node.default_model,
        "fallback_model": node.fallback_model,
        "timeout": node.timeout,
        "is_active": node.is_active,
        "enable_fallback": node.enable_fallback,
        "priority": node.priority,
        "updated_at": node.updated_at.isoformat() if node.updated_at else None,
    }


def list_relay_nodes(db: Session) -> list[dict[str, Any]]:
    """获取所有已配置中转站节点"""
    nodes = db.execute(select(AIRelayNode).order_by(AIRelayNode.priority.asc(), AIRelayNode.id.asc())).scalars().all()
    return [_serialize_relay_node(n) for n in nodes]


def create_relay_node(
    db: Session,
    name: str,
    base_url: str,
    api_key: str,
    default_model: str,
    fallback_model: str = "deepseek-chat",
    timeout: int = 15,
    is_active: int = 0,
    enable_fallback: int = 1,
    priority: int = 0,
) -> dict[str, Any]:
    """创建新中转站节点"""
    clean_url = normalize_base_url(base_url)
    node = AIRelayNode(
        name=name.strip() or "自定义中转站",
        base_url=clean_url,
        api_key=api_key.strip(),
        default_model=default_model.strip() or "gpt-4o-mini",
        fallback_model=fallback_model.strip() or "deepseek-chat",
        timeout=timeout or 15,
        is_active=0,
        enable_fallback=enable_fallback,
        priority=priority,
        created_at=now(),
        updated_at=now(),
    )
    db.add(node)
    db.commit()
    db.refresh(node)
    if is_active == 1:
        return activate_relay_node(db, node.id)
    refresh_runtime_nodes_cache(db)
    return _serialize_relay_node(node)


def update_relay_node(
    db: Session,
    node_id: int,
    name: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    default_model: Optional[str] = None,
    fallback_model: Optional[str] = None,
    timeout: Optional[int] = None,
    is_active: Optional[int] = None,
    enable_fallback: Optional[int] = None,
    priority: Optional[int] = None,
) -> dict[str, Any]:
    """更新中转站节点信息"""
    node = db.get(AIRelayNode, node_id)
    if not node:
        raise ValueError(f"未找到中转站节点记录 (ID: {node_id})")
    if name is not None:
        node.name = name.strip()
    if base_url is not None:
        node.base_url = normalize_base_url(base_url)
    if api_key is not None and api_key.strip() and not _is_masked_secret(api_key):
        node.api_key = api_key.strip()
    if default_model is not None:
        node.default_model = default_model.strip()
    if fallback_model is not None:
        node.fallback_model = fallback_model.strip()
    if timeout is not None:
        node.timeout = timeout
    if enable_fallback is not None:
        node.enable_fallback = enable_fallback
    if priority is not None:
        node.priority = priority
    node.updated_at = now()
    db.commit()
    db.refresh(node)
    if is_active == 1:
        return activate_relay_node(db, node.id)
    if node.is_active == 1:
        sync_active_node_to_runtime(db, node)
    refresh_runtime_nodes_cache(db)
    return _serialize_relay_node(node)


def delete_relay_node(db: Session, node_id: int) -> None:
    """删除中转站节点"""
    node = db.get(AIRelayNode, node_id)
    if not node:
        return
    was_active = (node.is_active == 1)
    db.delete(node)
    db.commit()
    if was_active:
        remaining = db.execute(select(AIRelayNode).order_by(AIRelayNode.id.asc())).scalars().first()
        if remaining:
            activate_relay_node(db, remaining.id)
        else:
            refresh_runtime_nodes_cache(db)
    else:
        refresh_runtime_nodes_cache(db)


def activate_relay_node(db: Session, node_id: int) -> dict[str, Any]:
    """一键切换全局主用中转站节点"""
    node = db.get(AIRelayNode, node_id)
    if not node:
        raise ValueError(f"未找到中转站节点记录 (ID: {node_id})")
    all_nodes = db.execute(select(AIRelayNode)).scalars().all()
    for n in all_nodes:
        n.is_active = 1 if n.id == node_id else 0
    db.commit()
    db.refresh(node)
    sync_active_node_to_runtime(db, node)
    refresh_runtime_nodes_cache(db)
    return _serialize_relay_node(node)


DEFAULT_RELAY_HEADERS = {
    "Originator": "codex_cli_rs",
    "User-Agent": "codex_cli_rs/0.101.0 (Mac OS; arm64)",
    "Version": "0.101.0",
}


def guess_model_provider(model_code: str) -> str:
    """根据模型代码推测提供商名称"""
    code = (model_code or "").lower()
    if "claude" in code:
        return "Anthropic"
    if "gpt" in code or "o1" in code or "o3" in code or "dall-e" in code:
        return "OpenAI"
    if "deepseek" in code:
        return "DeepSeek"
    if "gemini" in code:
        return "Google"
    if "qwen" in code:
        return "Qwen"
    if "glm" in code or "chatglm" in code:
        return "Zhipu"
    if "llama" in code:
        return "Meta"
    if "mistral" in code or "mixtral" in code:
        return "Mistral"
    return "Custom"


def create_relay_http_client(timeout: float) -> httpx.Client:
    """创建用于中转站通信的 HTTP 客户端，具备环境代理容错自愈能力"""
    try:
        return httpx.Client(timeout=timeout)
    except Exception as e:
        if "socks" in str(e).lower() or "proxy" in str(e).lower():
            return httpx.Client(timeout=timeout, trust_env=False)
        raise


def fetch_remote_relay_models(
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    timeout: int = 12,
) -> list[dict[str, Any]]:
    """向中转站发送请求，自动探测真实可用模型列表（兼容 CC Switch 自动拉取逻辑）"""
    clean_url = normalize_base_url(base_url or RUNTIME_CONFIG["base_url"])
    key = api_key or RUNTIME_CONFIG["api_key"]
    if not key:
        raise ValueError("请先输入中转站 API Key 再进行模型检测")

    endpoint = f"{clean_url}/models"
    endpoints_to_try = [endpoint]
    if clean_url.endswith("/v1"):
        endpoints_to_try.append(f"{clean_url[:-3]}/models")
    else:
        endpoints_to_try.append(f"{clean_url}/v1/models")

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        **DEFAULT_RELAY_HEADERS,
    }

    last_resp = None
    payload = None
    with create_relay_http_client(timeout=float(timeout)) as client:
        for ep in endpoints_to_try:
            try:
                resp = client.get(ep, headers=headers)
                last_resp = resp
                if resp.status_code == 200:
                    payload = resp.json()
                    break
                elif resp.status_code == 404:
                    continue
                else:
                    break
            except Exception:
                continue

    if payload is None:
        if last_resp is not None:
            err_msg = last_resp.text[:300]
            raise RuntimeError(f"中转站返回 HTTP {last_resp.status_code}: {err_msg}")
        raise RuntimeError(f"无法连通中转站地址 [{clean_url}]，请检查网络或地址有效性")

    raw_items = []
    if isinstance(payload, dict):
        raw_items = payload.get("data") or payload.get("models") or []
    elif isinstance(payload, list):
        raw_items = payload

    models: list[dict[str, Any]] = []
    seen = set()
    for item in raw_items:
        m_id = ""
        if isinstance(item, dict):
            m_id = str(item.get("id") or item.get("model") or item.get("name") or "").strip()
        elif isinstance(item, str):
            m_id = item.strip()

        if m_id and m_id not in seen:
            seen.add(m_id)
            models.append({
                "model_code": m_id,
                "model_name": m_id,
                "provider": guess_model_provider(m_id),
                "category": "中转站自动检测",
                "status": 1,
            })

    if not models:
        raise RuntimeError("未能从中转站获取到有效模型列表，请确认 API Key 权限或中转站服务状态")

    return models


def sanitize_chat_output(text: str) -> str:
    """清洗 AI 聊天生成内容，剥离思考标签、思维推导前缀及机器特征"""
    if not text:
        return ""
    cleaned = text.strip()
    if "<think>" in cleaned and "</think>" in cleaned:
        cleaned = cleaned.split("</think>", 1)[1].strip()
    elif "<think>" in cleaned:
        cleaned = cleaned.split("<think>", 1)[0].strip()

    # 严禁将纯英文思维推导过程（如 We need..., The user..., I need..., Count:...）泄露为私信回复
    low = cleaned.lower()
    if any(low.startswith(p) for p in ["we need", "the user", "i need", "user wants", "user asked", "let's craft", "output only", "count:"]) or ("count:" in low or "characters?" in low or (low.count("+") >= 2 and low.count("=") >= 1)):
        # 若思维链末尾包含引用的纯净日语句子，尝试提取
        lines = [l.strip() for l in cleaned.replace('"', '\n').replace('”', '\n').split('\n') if l.strip()]
        for l in reversed(lines):
            # 包含平假名或片假名且不含英文推导词与加号计算特征
            if any('\u3040' <= c <= '\u30ff' for c in l) and not any(k in l.lower() for k in ["we need", "user", "output", "count", "+", "="]):
                cleaned = l
                break
        else:
            return ""

    thought_markers = ["我们需要", "根据要求", "用户要求", "思考过程", "分析如下", "下面是", "回复如下", "可以写：", "可以写:"]
    if any(tm in cleaned for tm in ["我们需要", "思考过程", "分析如下", "用户要求"]):
        lines = [l.strip() for l in cleaned.replace("。", "。\n").split("\n") if l.strip()]
        for l in reversed(lines):
            if not any(k in l for k in ["我们需要", "用户要求", "要求：", "任务：", "可以写"]) and len(l) >= 6:
                cleaned = l
                break
        if "可以写：" in cleaned or "可以写:" in cleaned:
            cleaned = cleaned.split("可以写")[-1].lstrip("：: \t")

    return cleaned.strip("\"'「」“” ")


def call_openai_chat_completions(
    model: str,
    messages: list[dict[str, Any]],
    temperature: float = 0.75,
    max_tokens: int = 260,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    timeout: Optional[int] = None,
) -> str:
    """标准 OpenAI 兼容协议客户端调用"""
    clean_url = normalize_base_url(base_url or RUNTIME_CONFIG['base_url'])
    endpoint = f"{clean_url}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key or RUNTIME_CONFIG['api_key']}",
        **DEFAULT_RELAY_HEADERS,
    }
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    req_timeout = timeout or RUNTIME_CONFIG.get("timeout", 15)

    endpoints_to_try = [endpoint]
    if clean_url.endswith("/v1"):
        endpoints_to_try.append(f"{clean_url[:-3]}/chat/completions")
    else:
        endpoints_to_try.append(f"{clean_url}/v1/chat/completions")

    last_resp = None
    data = None
    with create_relay_http_client(timeout=float(req_timeout)) as client:
        for ep in endpoints_to_try:
            try:
                resp = client.post(ep, headers=headers, json=payload)
                last_resp = resp
                content_type = resp.headers.get("content-type", "").lower()
                is_html = (
                    "text/html" in content_type
                    or resp.text.strip().lower().startswith("<!doctype")
                    or resp.text.strip().lower().startswith("<html")
                )
                if resp.status_code == 200 and not is_html:
                    data = resp.json()
                    break
                elif resp.status_code == 404 or is_html:
                    continue
                else:
                    break
            except Exception:
                continue

    if data is None:
        if last_resp is not None:
            content_type = last_resp.headers.get("content-type", "").lower()
            is_html = (
                "text/html" in content_type
                or last_resp.text.strip().lower().startswith("<!doctype")
                or last_resp.text.strip().lower().startswith("<html")
            )
            if is_html:
                raise RuntimeError(
                    f"中转站返回了 HTML 单页网页内容而非 JSON 数据，可能基础网址路径不匹配或目标站开启了安全防护: {last_resp.text[:150]}"
                )
            err_msg = last_resp.text[:300]
            raise RuntimeError(f"HTTP {last_resp.status_code}: {err_msg}")
        raise RuntimeError(f"未能连通模型调用接口 [{clean_url}]，请检查网络或中转站状态")

    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"返回结果无 choices: {str(data)[:200]}")
    msg = choices[0].get("message") or {}
    finish_reason = str(choices[0].get("finish_reason") or "").lower()
    content = msg.get("content") or ""
    if not content:
        # 若因 token 上限截断导致正文未输出，严禁泄露内部推理过程
        if finish_reason in ("length", "max_tokens"):
            raise RuntimeError("模型在思维推导阶段达到 token 配额上限未生成正文，需调高 max_tokens")
        content = (
            msg.get("reasoning_content")
            or msg.get("reasoning")
            or choices[0].get("text")
            or ""
        )
    cleaned = sanitize_chat_output(content.strip())
    if not cleaned:
        raise RuntimeError("模型输出内容未能通过合规清洗（疑似思维链残片或空文本）")
    return cleaned


def ping_specific_model(
    test_model_code: str,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    timeout: Optional[int] = 10,
) -> dict[str, Any]:
    """后台测试特定模型是否可用及响应耗时"""
    start_time = time.time()
    low_m = (test_model_code or "").lower()
    ping_tokens = 350 if any(k in low_m for k in ["flash", "r1", "reasoner", "thinking"]) else 35
    try:
        content = call_openai_chat_completions(
            model=test_model_code,
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=ping_tokens,
            temperature=0.7,
            base_url=base_url,
            api_key=api_key,
            timeout=timeout or 10,
        )
        latency = round((time.time() - start_time) * 1000, 2)
        return {
            "code": 200,
            "status": "online",
            "model_tested": test_model_code,
            "latency": f"{latency}ms",
            "latency_ms": latency,
            "sample_response": content or "OK",
        }
    except Exception as e:
        latency = round((time.time() - start_time) * 1000, 2)
        err_str = str(e)
        if "token 配额上限" in err_str or "max_tokens" in err_str:
            return {
                "code": 200,
                "status": "online",
                "model_tested": test_model_code,
                "latency": f"{latency}ms",
                "latency_ms": latency,
                "sample_response": "在线 (推理就绪)",
            }
        raise RuntimeError(f"[{test_model_code}] ({latency}ms) 调用异常: {e}")


def execute_llm_with_fallback(
    messages: list[dict[str, Any]],
    account_id: Optional[str] = None,
    preferred_model: Optional[str] = None,
    scenario_model: Optional[str] = None,
    temperature: float = 0.75,
    max_tokens: int = 260,
    db: Optional[Session] = None,
) -> tuple[str, str]:
    """
    智能三级模型路由与容灾降级调用器
    优先级决策顺序：
    1. 账号专属绑定模型 (custom_model from x_account_personas)
    2. 请求传入/场景指定模型 (preferred_model / scenario_model)
    3. 全局默认模型 (RUNTIME_CONFIG["default_model"])

    容灾降级：
    主调模型若遇超时或报错，自动秒级切换至备用模型 (RUNTIME_CONFIG["fallback_model"])。
    返回: (生成文本, 最终使用的模型名称)
    """
    primary_model = ""
    target_temperature = temperature

    # 1. 优先级一：账号专属配置
    if account_id and db:
        try:
            persona = db.execute(
                select(XAccountPersona).where(XAccountPersona.account_id == str(account_id))
            ).scalars().first()
            if persona:
                if persona.custom_model and persona.custom_model.strip():
                    primary_model = persona.custom_model.strip()
                if persona.temperature is not None and persona.temperature > 0:
                    target_temperature = persona.temperature
        except Exception as e:
            LOGGER.debug("读取账号专属人设模型异常: %s", e)

    # 2. 优先级二：调用传参首选模型
    if not primary_model and preferred_model:
        primary_model = preferred_model.strip()

    # 3. 优先级三：控制中心后台全局默认模型 (如 deepseek-v4-flash)
    if not primary_model:
        primary_model = RUNTIME_CONFIG.get("default_model")

    # 4. 优先级四：业务场景备用模型
    if not primary_model and scenario_model:
        primary_model = scenario_model.strip()

    if not primary_model:
        primary_model = "deepseek-v4-flash"

    # 针对具备推理特征模型自动保障 token 配额，防止思维链过早截断
    target_tokens = max_tokens
    low_m = primary_model.lower()
    if any(k in low_m for k in ["flash", "r1", "reasoner", "thinking"]):
        if target_tokens < 800:
            target_tokens = 800

    # --- 执行首选模型 ---
    try:
        content = call_openai_chat_completions(
            model=primary_model,
            messages=messages,
            temperature=target_temperature,
            max_tokens=target_tokens,
            base_url=RUNTIME_CONFIG.get("base_url"),
            api_key=RUNTIME_CONFIG.get("api_key"),
            timeout=RUNTIME_CONFIG.get("timeout", 15),
        )
        return content, primary_model
    except Exception as primary_err:
        LOGGER.warning("首选模型 [%s] 调用失败: %s，启动容灾降级...", primary_model, primary_err)

        # --- 容灾降级：根据降级策略构建备用中转站与模型候选链 ---
        fallback_mode = RUNTIME_CONFIG.get("fallback_mode") or "CURRENT_RELAY"
        cached_nodes = RUNTIME_CONFIG.get("relay_nodes_cache") or []
        if not cached_nodes and db:
            cached_nodes = refresh_runtime_nodes_cache(db)
        candidates: list[dict[str, Any]] = []

        if fallback_mode == "SPECIFIC_RELAY":
            target_id = RUNTIME_CONFIG.get("fallback_relay_id")
            specific_node = next((n for n in cached_nodes if n.get("id") == target_id), None)
            if specific_node and specific_node.get("base_url"):
                target_m = specific_node.get("fallback_model") or specific_node.get("default_model") or "deepseek-chat"
                candidates.append({
                    "label": f"备选中转站[{specific_node.get('name')}]",
                    "base_url": specific_node.get("base_url"),
                    "api_key": specific_node.get("api_key"),
                    "model": target_m,
                    "timeout": specific_node.get("timeout", 15),
                })
            # 本中转站备用作为辅助链路
            local_fb = RUNTIME_CONFIG.get("fallback_model") or "deepseek-chat"
            if local_fb != primary_model:
                candidates.append({
                    "label": "本中转站备用",
                    "base_url": RUNTIME_CONFIG.get("base_url"),
                    "api_key": RUNTIME_CONFIG.get("api_key"),
                    "model": local_fb,
                    "timeout": RUNTIME_CONFIG.get("timeout", 15),
                })

        elif fallback_mode == "MULTI_RELAY_CHAIN":
            # 1. 尝试当前站的备用模型（若与主模型不同）
            local_fb = RUNTIME_CONFIG.get("fallback_model") or "deepseek-chat"
            if local_fb != primary_model:
                candidates.append({
                    "label": "当前中转站备用模型",
                    "base_url": RUNTIME_CONFIG.get("base_url"),
                    "api_key": RUNTIME_CONFIG.get("api_key"),
                    "model": local_fb,
                    "timeout": RUNTIME_CONFIG.get("timeout", 15),
                })
            # 2. 依次尝试所有启用的备选中转站
            curr_url = normalize_base_url(RUNTIME_CONFIG.get("base_url", ""))
            for n in cached_nodes:
                if n.get("enable_fallback") and normalize_base_url(n.get("base_url", "")) != curr_url:
                    target_m = n.get("fallback_model") or n.get("default_model") or "deepseek-chat"
                    candidates.append({
                        "label": f"备选中转站[{n.get('name')}]",
                        "base_url": n.get("base_url"),
                        "api_key": n.get("api_key"),
                        "model": target_m,
                        "timeout": n.get("timeout", 15),
                    })
            if not candidates:
                alt_model = "gpt-4o-mini" if primary_model != "gpt-4o-mini" else "deepseek-chat"
                candidates.append({
                    "label": "本中转站备用",
                    "base_url": RUNTIME_CONFIG.get("base_url"),
                    "api_key": RUNTIME_CONFIG.get("api_key"),
                    "model": alt_model,
                    "timeout": RUNTIME_CONFIG.get("timeout", 15),
                })

        else:
            # CURRENT_RELAY (默认：本中转站优先，失败时联动其他启用节点)
            local_fb = RUNTIME_CONFIG.get("fallback_model") or "deepseek-chat"
            if local_fb != primary_model:
                candidates.append({
                    "label": "本中转站备用",
                    "base_url": RUNTIME_CONFIG.get("base_url"),
                    "api_key": RUNTIME_CONFIG.get("api_key"),
                    "model": local_fb,
                    "timeout": RUNTIME_CONFIG.get("timeout", 15),
                })
            # 自动追加其它启用的备选中转站，防止主站单点故障
            curr_url = normalize_base_url(RUNTIME_CONFIG.get("base_url", ""))
            for n in cached_nodes:
                if n.get("enable_fallback") and normalize_base_url(n.get("base_url", "")) != curr_url:
                    target_m = n.get("fallback_model") or n.get("default_model") or "deepseek-chat"
                    candidates.append({
                        "label": f"备选中转站[{n.get('name')}]",
                        "base_url": n.get("base_url"),
                        "api_key": n.get("api_key"),
                        "model": target_m,
                        "timeout": n.get("timeout", 15),
                    })

        errors: list[str] = []
        for cand in candidates:
            try:
                cand_tokens = max_tokens
                cand_m_low = cand["model"].lower()
                if any(k in cand_m_low for k in ["flash", "r1", "reasoner", "thinking"]):
                    if cand_tokens < 800:
                        cand_tokens = 800
                content = call_openai_chat_completions(
                    model=cand["model"],
                    messages=messages,
                    temperature=target_temperature,
                    max_tokens=cand_tokens,
                    base_url=cand["base_url"],
                    api_key=cand["api_key"],
                    timeout=cand.get("timeout", 15),
                )
                return content, f"{cand['model']} ({cand['label']}降级生效)"
            except Exception as cand_err:
                LOGGER.warning("备用节点 [%s] 调用失败: %s", cand["label"], cand_err)
                errors.append(f"{cand['label']} [{cand['model']}]: {cand_err}")

        raise RuntimeError(
            f"主模型 [{primary_model}] 及所有应急降级备用节点均调用失败: " + " | ".join(errors)
        )


def detect_target_language(text: str, preferred_language: Optional[str] = None) -> str:
    """Resolve explicit language ('ja' | 'zh' | 'en') or infer from input text."""
    lang = str(preferred_language or "auto").strip().lower()
    if lang in {"ja", "zh", "en"}:
        return lang
    if not text:
        return "en"
    kana_cnt = sum(1 for ch in text if "\u3040" <= ch <= "\u30ff")
    if kana_cnt >= 2:
        return "ja"
    cjk_cnt = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    if cjk_cnt >= 3:
        return "zh"
    return "en"


def build_scenario_messages(
    *,
    scenario: str,
    target_language: str = "auto",
    persona_system_prompt: str = "",
    target_tweet_content: str = "",
    chat_history: Optional[list[dict[str, Any]]] = None,
    customer_latest_message: str = "",
    topic: str = "",
) -> list[dict[str, str]]:
    """Build concise, scene-matched chat messages across DM, reply, followback, and timeline tweets."""
    norm_scenario = str(scenario or "dm_icebreaker").strip().lower()
    hint_source = (
        customer_latest_message
        or target_tweet_content
        or topic
        or persona_system_prompt
        or ""
    )
    lang = detect_target_language(hint_source, target_language)
    custom_persona = (persona_system_prompt or "").strip()

    if norm_scenario == "comment_reply":
        if lang == "ja":
            default_sys = "あなたはX（Twitter）の一般ユーザーです。敬語は使わず自然なタメ口で短く親しみやすく返信します。"
            user_prompt = (
                "次のXポストの内容に合う自然な一言リプライを作成してください。\n"
                "- 敬語（です・ます）禁止、文末の「。」禁止、20文字以内。\n"
                "- 余計な説明や引用符は出さず返信テキストのみ出力。\n"
                f"対象ポスト: {target_tweet_content[:400]}"
            )
        elif lang == "zh":
            default_sys = "你是一名真实的推特个人用户，语气自然真诚、像朋友一样互动。"
            user_prompt = (
                "请针对下面这条 X 推文写一条简短自然的真人评论回复。\n"
                "- 18字以内，不要客服腔，不要井号标签与多余符号，只输出评论正文。\n"
                f"推文内容: {target_tweet_content[:400]}"
            )
        else:
            default_sys = "You are a real, casual everyday user on X replying naturally to posts you relate to."
            user_prompt = (
                "Write ONE concise, natural, human-sounding reply to this X post in matching language.\n"
                "- Keep it under 15 words, no hashtags, no quotes, output ONLY the reply text.\n"
                f"Post: {target_tweet_content[:400]}"
            )
    elif norm_scenario == "casual_tweet":
        clean_topic = (topic or target_tweet_content or "everyday life and coffee").strip()[:180]
        if lang == "ja":
            default_sys = "あなたはX（Twitter）の日常アカウント本人です。独り言や日常のつぶやきをタメ口で投稿します。"
            user_prompt = (
                f"テーマ「{clean_topic}」に沿った自然な日常短文ポストを1つだけ作成してください。\n"
                "- 他人への返信や私信ではなく自分のタイムライン向けの一人称投稿、ハッシュタグや文末の「。」なし、40字以内。\n"
                "- 投稿テキストのみ出力。"
            )
        elif lang == "zh":
            default_sys = "你是一名真实的推特个人博主，以第一人称记录自然日常。"
            user_prompt = (
                f"围绕主题“{clean_topic}”写一条发在自己主页的日常短动态（不是回复别人或私信）。\n"
                "- 35字以内，不要标签与多余引号，仅输出正文。"
            )
        else:
            default_sys = "You are an everyday X user posting a genuine 1-sentence timeline update (NOT a reply or DM)."
            user_prompt = (
                f"Write ONE original casual timeline post inspired by: \"{clean_topic}\".\n"
                "- First-person, under 20 words, zero hashtags, no quotes. Output ONLY the post text."
            )
    elif norm_scenario == "dm_followback":
        if lang == "ja":
            default_sys = "You are an authentic, friendly Japanese Twitter user in Tokyo."
            user_prompt = (
                f"Task: Write a warm, casual DM thanking blogger @{target_tweet_content or 'friend'} for following back.\n"
                "Keep it under 40 Japanese characters, friendly and natural. Output ONLY the message text in Japanese."
            )
        elif lang == "zh":
            default_sys = "你是一名真诚友好的个人推特用户。"
            user_prompt = (
                f"写一句简短自然的私信打招呼，感谢刚互关的博主（对方信息：{target_tweet_content[:200]}）。\n"
                "35字以内，轻松友好，只输出消息正文。"
            )
        else:
            default_sys = "You are a friendly, authentic everyday user on X."
            user_prompt = (
                f"Write ONE short, warm casual DM thanking this user for following back ({target_tweet_content[:200]}).\n"
                "Under 20 words, friendly, no spam, output ONLY the DM text."
            )
    elif norm_scenario == "dm_reply":
        history_str = "\n".join(
            [f"{m.get('sender', 'user')}: {m.get('text', '')}" for m in (chat_history or [])[-6:]]
        )
        if lang == "ja":
            default_sys = "You are an authentic, friendly Japanese Twitter user in Tokyo."
            user_prompt = (
                f"Task: Reply naturally and authentically to the latest direct message on Twitter in Japanese.\n"
                f"Chat context:\n{history_str}\n"
                f"Latest customer message: \"{customer_latest_message}\"\n"
                f"Requirements:\n"
                f"- Match tone and persona. Casual, warm, concise (1 short natural sentence).\n"
                f"- Strictly output ONLY the final Japanese reply text, without any notes, character counts, or commentary."
            )
        elif lang == "zh":
            default_sys = "你是一名真诚友好的个人推特用户。"
            user_prompt = (
                f"根据以下聊天上下文，自然回复用户的最新私信：\n{history_str}\n最新消息: \"{customer_latest_message}\"\n"
                "语气自然友好，简短一句话，仅输出最终回复正文。"
            )
        else:
            default_sys = "You are a friendly, authentic everyday user on X."
            user_prompt = (
                f"Reply naturally and concisely (1 short casual sentence) to this X DM.\n"
                f"Chat context:\n{history_str}\nLatest message: \"{customer_latest_message}\"\n"
                "Output ONLY the reply text."
            )
    else:
        if lang == "ja":
            default_sys = "You are an authentic, friendly Japanese Twitter user in Tokyo."
            user_prompt = (
                f"Task: Generate a short, natural, friendly 1-sentence Twitter direct message (DM) icebreaker in polite yet warm Japanese.\n"
                f"Target blogger dynamic / bio: {target_tweet_content}\n"
                f"Requirements:\n"
                f"- Refer casually to their post or bio, sound like an authentic friend.\n"
                f"- Keep it concise (1 short natural sentence).\n"
                f"- Strictly output ONLY the final message text in Japanese, without any notes, character counts, or commentary."
            )
        elif lang == "zh":
            default_sys = "你是一名真诚友好的个人推特用户。"
            user_prompt = (
                f"结合对方推文或简介写一句简短友好的推特私信破冰招呼（对方动态: {target_tweet_content[:300]}）。\n"
                "一句话，35字以内，像朋友聊天，仅输出最终正文。"
            )
        else:
            default_sys = "You are a friendly, authentic everyday user on X."
            user_prompt = (
                f"Write ONE short, warm, friendly X DM icebreaker referencing this user's post or bio: {target_tweet_content[:300]}\n"
                "Keep it under 20 words, natural and casual, output ONLY the message text."
            )

    return [
        {"role": "system", "content": custom_persona or default_sys},
        {"role": "user", "content": user_prompt},
    ]

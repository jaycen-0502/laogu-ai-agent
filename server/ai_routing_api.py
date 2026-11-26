# -*- coding: utf-8 -*-
"""
老谷控制中心 - 动态智能模型路由与 X 业务接口
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .ai_routing_service import (
    RUNTIME_CONFIG,
    activate_relay_node,
    build_scenario_messages,
    create_relay_node,
    delete_relay_node,
    execute_llm_with_fallback,
    fetch_remote_relay_models,
    init_routing_defaults,
    list_relay_nodes,
    normalize_base_url,
    ping_specific_model,
    sanitize_relay_config_response,
    update_relay_node,
    update_runtime_config_db,
)
from .models import AIModelRegistry, AIRelayConfig, AIRelayNode, Agent, XAccountPersona, now

LOGGER = logging.getLogger("laogu.server.ai_routing_api")


class FetchRemoteModelsRequest(BaseModel):
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    relay_id: Optional[int] = None
    auto_sync_registry: Optional[bool] = True


class RelayConfigUpdate(BaseModel):
    base_url: str
    api_key: Optional[str] = ""
    default_model: str
    fallback_model: Optional[str] = "deepseek-chat"
    fallback_mode: Optional[str] = "CURRENT_RELAY"
    fallback_relay_id: Optional[int] = None
    timeout: Optional[int] = 15


class RelayNodeCreateDTO(BaseModel):
    name: str
    base_url: str
    api_key: str
    default_model: str
    fallback_model: Optional[str] = "deepseek-chat"
    timeout: Optional[int] = 15
    is_active: Optional[int] = 0
    enable_fallback: Optional[int] = 1
    priority: Optional[int] = 0


class RelayNodeUpdateDTO(BaseModel):
    name: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    default_model: Optional[str] = None
    fallback_model: Optional[str] = None
    timeout: Optional[int] = None
    is_active: Optional[int] = None
    enable_fallback: Optional[int] = None
    priority: Optional[int] = None


class RelayPingRequest(BaseModel):
    test_model_code: Optional[str] = None


class ModelTestRequest(BaseModel):
    test_model_code: str
    base_url: Optional[str] = None
    api_key: Optional[str] = None


class ModelRegistryCreate(BaseModel):
    model_name: str
    model_code: str
    provider: Optional[str] = ""
    category: Optional[str] = ""
    status: Optional[int] = 1


class ModelRegistryUpdate(BaseModel):
    model_name: Optional[str] = None
    model_code: Optional[str] = None
    provider: Optional[str] = None
    category: Optional[str] = None
    status: Optional[int] = None


class XAccountPersonaDTO(BaseModel):
    account_id: str
    persona_name: Optional[str] = ""
    system_prompt: Optional[str] = ""
    custom_model: Optional[str] = ""  # 为空则继承全局
    temperature: Optional[float] = 0.75


class GenerateIcebreakerDTO(BaseModel):
    account_id: str
    persona_system_prompt: str
    target_tweet_content: str
    custom_model: Optional[str] = None
    temperature: Optional[float] = 0.75
    scenario: Optional[str] = None
    target_language: Optional[str] = "ja"


class GenerateReplyDTO(BaseModel):
    account_id: str
    persona_system_prompt: str
    chat_history: list[dict[str, Any]]
    customer_latest_message: str
    custom_model: Optional[str] = None
    temperature: Optional[float] = 0.75
    target_language: Optional[str] = "ja"


class AgentAIGenerateDTO(BaseModel):
    account_id: str = "default"
    scenario: str = "dm_icebreaker"
    target_language: Optional[str] = "auto"
    persona_system_prompt: str = ""
    target_tweet_content: str = ""
    chat_history: list[dict[str, Any]] = []
    customer_latest_message: str = ""
    topic: str = ""
    custom_model: Optional[str] = None
    temperature: Optional[float] = 0.75


def register_ai_routing_routes(
    app: FastAPI,
    get_db: Callable[[], Session],
    current_user: Optional[Callable] = None,
    current_agent: Optional[Callable] = None,
    current_user_or_agent: Optional[Callable] = None,
) -> None:
    """注册动态模型路由与 X 业务端点"""

    def _deny_unconfigured() -> None:
        raise HTTPException(status_code=401, detail="Unauthorized")

    def require_admin(user=Depends(current_user or _deny_unconfigured)):
        if getattr(user, "role", None) != "ADMIN":
            raise HTTPException(status_code=403, detail="仅系统管理员可以访问全局模型路由")
        return user

    def require_agent(agent=Depends(current_agent or _deny_unconfigured)):
        return agent

    principal_dep = current_user_or_agent or current_user or _deny_unconfigured

    def require_operator_or_agent(principal=Depends(principal_dep)):
        if not isinstance(principal, Agent) and getattr(principal, "role", None) not in {"ADMIN", "OWNER"}:
            raise HTTPException(status_code=403, detail="无权执行此操作")
        return principal

    def _collect_models(db: Session) -> list[dict[str, Any]]:
        items = db.execute(select(AIModelRegistry).order_by(AIModelRegistry.id.asc())).scalars().all()
        model_list = [
            {
                "id": m.id,
                "model_name": m.model_name,
                "model_code": m.model_code,
                "provider": m.provider,
                "category": m.category,
                "status": m.status,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in items
        ]
        existing_codes = {m["model_code"] for m in model_list}
        try:
            from .models import AIProvider
            providers = db.execute(select(AIProvider).where(AIProvider.status == "ENABLED")).scalars().all()
            for prov in providers:
                for p_model in (prov.available_models or []):
                    p_code = str(p_model).strip()
                    if p_code and p_code not in existing_codes:
                        existing_codes.add(p_code)
                        model_list.append({
                            "id": None,
                            "model_name": f"{p_code} ({prov.name})",
                            "model_code": p_code,
                            "provider": prov.name,
                            "category": "服务商动态同步",
                            "status": 1,
                            "created_at": None,
                        })
        except Exception as err:
            LOGGER.debug("聚合 AIProvider 模型列表非阻断提示: %s", err)
        return model_list

    # ================= 1. Web 后台：通道配置热更新与读取 =================
    @app.get("/api/admin/config")
    @app.get("/admin/config")
    def get_relay_config(user=Depends(require_admin), db: Session = Depends(get_db)):
        init_routing_defaults(db)
        return {
            "code": 200,
            "data": sanitize_relay_config_response(RUNTIME_CONFIG),
        }

    @app.post("/api/admin/config/update")
    @app.post("/admin/config/update")
    def update_config(cfg: RelayConfigUpdate, user=Depends(require_admin), db: Session = Depends(get_db)):
        """后台一键更改中转站、默认模型及版本"""
        init_routing_defaults(db)
        try:
            saved = update_runtime_config_db(
                db=db,
                base_url=cfg.base_url,
                api_key=cfg.api_key or "",
                default_model=cfg.default_model,
                fallback_model=cfg.fallback_model or "deepseek-chat",
                fallback_mode=cfg.fallback_mode or "CURRENT_RELAY",
                fallback_relay_id=cfg.fallback_relay_id,
                timeout=cfg.timeout or 15,
            )
            return {
                "code": 200,
                "message": "配置与默认模型已热更新，即时生效！",
                "data": saved,
            }
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"保存配置异常: {e}")

    # ================= 1.2 Web 后台：多中转站池维护与切换 =================
    @app.get("/api/admin/relays")
    @app.get("/admin/relays")
    def get_relays_endpoint(user=Depends(require_admin), db: Session = Depends(get_db)):
        init_routing_defaults(db)
        return {"code": 200, "data": list_relay_nodes(db)}

    @app.post("/api/admin/relays")
    @app.post("/admin/relays")
    def create_relay_endpoint(dto: RelayNodeCreateDTO, user=Depends(require_admin), db: Session = Depends(get_db)):
        init_routing_defaults(db)
        try:
            node = create_relay_node(
                db=db,
                name=dto.name,
                base_url=dto.base_url,
                api_key=dto.api_key,
                default_model=dto.default_model,
                fallback_model=dto.fallback_model or "deepseek-chat",
                timeout=dto.timeout or 15,
                is_active=dto.is_active or 0,
                enable_fallback=dto.enable_fallback if dto.enable_fallback is not None else 1,
                priority=dto.priority or 0,
            )
            return {"code": 200, "message": "中转站节点已成功添加！", "data": node}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.put("/api/admin/relays/{relay_id}")
    @app.put("/admin/relays/{relay_id}")
    @app.post("/api/admin/relays/{relay_id}")
    @app.post("/admin/relays/{relay_id}")
    def update_relay_endpoint(relay_id: int, dto: RelayNodeUpdateDTO, user=Depends(require_admin), db: Session = Depends(get_db)):
        init_routing_defaults(db)
        try:
            updated = update_relay_node(
                db=db,
                node_id=relay_id,
                name=dto.name,
                base_url=dto.base_url,
                api_key=dto.api_key,
                default_model=dto.default_model,
                fallback_model=dto.fallback_model,
                timeout=dto.timeout,
                is_active=dto.is_active,
                enable_fallback=dto.enable_fallback,
                priority=dto.priority,
            )
            return {"code": 200, "message": "中转站节点已更新！", "data": updated}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.delete("/api/admin/relays/{relay_id}")
    @app.delete("/admin/relays/{relay_id}")
    def delete_relay_endpoint(relay_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
        init_routing_defaults(db)
        try:
            delete_relay_node(db=db, node_id=relay_id)
            return {"code": 200, "message": "中转站节点已移除！"}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/admin/relays/{relay_id}/activate")
    @app.post("/admin/relays/{relay_id}/activate")
    def activate_relay_endpoint(relay_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
        init_routing_defaults(db)
        try:
            activated = activate_relay_node(db=db, node_id=relay_id)
            return {"code": 200, "message": f"已成功切换为主通道：[{activated.get('name')}]！", "data": activated}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/admin/relays/{relay_id}/ping")
    @app.post("/admin/relays/{relay_id}/ping")
    def ping_relay_node_endpoint(
        relay_id: int,
        req: Optional[RelayPingRequest] = None,
        user=Depends(require_admin),
        db: Session = Depends(get_db),
    ):
        """针对指定中转站节点执行连通性与延迟测速"""
        init_routing_defaults(db)
        node = db.get(AIRelayNode, relay_id)
        if not node:
            raise HTTPException(status_code=404, detail="未找到对应的中转站节点")
        test_model = (req.test_model_code if req and req.test_model_code else "").strip()
        target_model = test_model or node.default_model or "deepseek-chat"
        try:
            result = ping_specific_model(
                test_model_code=target_model,
                base_url=node.base_url,
                api_key=node.api_key,
                timeout=node.timeout or 10,
            )
            return {
                "code": 200,
                "message": f"节点 [{node.name}] 测速成功",
                "data": result,
            }
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"节点 [{node.name}] 测速异常: {e}")

    # ================= 1.5 Web 后台：自动拉取/检测中转站可用模型 (如 CC Switch) =================
    @app.post("/api/admin/models/fetch-remote")
    @app.post("/admin/models/fetch-remote")
    def fetch_remote_models_endpoint(req: FetchRemoteModelsRequest, user=Depends(require_admin), db: Session = Depends(get_db)):
        """一键自动检测并拉取中转站真实可用的模型列表"""
        init_routing_defaults(db)
        try:
            b_url = req.base_url or RUNTIME_CONFIG["base_url"]
            k_val = (req.api_key or "").strip()
            if not k_val:
                if req.relay_id:
                    node = db.get(AIRelayNode, req.relay_id)
                    if node and node.api_key:
                        k_val = node.api_key
                if not k_val and req.base_url:
                    clean_target = normalize_base_url(req.base_url)
                    matching = db.execute(
                        select(AIRelayNode).where(
                            (AIRelayNode.base_url == req.base_url)
                            | (AIRelayNode.base_url == clean_target)
                            | (AIRelayNode.base_url == f"{clean_target}/v1")
                        )
                    ).scalars().first()
                    if matching and matching.api_key:
                        k_val = matching.api_key
            if not k_val:
                k_val = RUNTIME_CONFIG.get("api_key", "")
            if not k_val:
                raise ValueError("请先输入中转站 API Key 再进行模型检测")

            models = fetch_remote_relay_models(base_url=b_url, api_key=k_val)

            synced_count = 0
            if req.auto_sync_registry:
                existing_codes = set(
                    db.execute(select(AIModelRegistry.model_code)).scalars().all()
                )
                for m in models:
                    if m["model_code"] not in existing_codes:
                        new_reg = AIModelRegistry(
                            model_name=m["model_name"],
                            model_code=m["model_code"],
                            provider=m["provider"],
                            category="中转站自动探测",
                            status=1,
                            created_at=now(),
                        )
                        db.add(new_reg)
                        existing_codes.add(m["model_code"])
                        synced_count += 1
                if synced_count > 0:
                    db.commit()

            return {
                "code": 200,
                "message": f"成功检测到 {len(models)} 个可用模型！已自动同步至模型库",
                "data": {
                    "models": models,
                    "synced_count": synced_count,
                },
            }
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"自动检测可用模型失败: {e}")

    # ================= 2. Web 后台：单模型即时测速/测活 =================
    @app.post("/api/admin/model/ping")
    @app.post("/admin/model/ping")
    def ping_model_endpoint(req: ModelTestRequest, user=Depends(require_admin), db: Session = Depends(get_db)):
        """后台测试特定模型是否可用及响应耗时"""
        init_routing_defaults(db)
        try:
            raw_key = (req.api_key or "").strip()
            resolved_key = (
                RUNTIME_CONFIG["api_key"]
                if (not raw_key or raw_key.startswith("****"))
                else raw_key
            )
            result = ping_specific_model(
                test_model_code=req.test_model_code,
                base_url=req.base_url or RUNTIME_CONFIG["base_url"],
                api_key=resolved_key,
            )
            return result
        except Exception as e:
            raise HTTPException(
                status_code=400,
                detail=f"模型 [{req.test_model_code}] 调用异常: {e}",
            )

    # ================= 3. Web 后台：模型字典管理 =================
    @app.get("/api/admin/models")
    @app.get("/admin/models")
    def list_models(user=Depends(require_admin), db: Session = Depends(get_db)):
        init_routing_defaults(db)
        return {
            "code": 200,
            "data": _collect_models(db),
        }

    @app.post("/api/admin/models")
    @app.post("/admin/models")
    def create_model(item: ModelRegistryCreate, user=Depends(require_admin), db: Session = Depends(get_db)):
        existing = db.execute(
            select(AIModelRegistry).where(AIModelRegistry.model_code == item.model_code.strip())
        ).scalars().first()
        if existing:
            raise HTTPException(status_code=400, detail=f"模型标识 [{item.model_code}] 已存在")

        m = AIModelRegistry(
            model_name=item.model_name.strip(),
            model_code=item.model_code.strip(),
            provider=item.provider.strip() if item.provider else "",
            category=item.category.strip() if item.category else "",
            status=item.status if item.status is not None else 1,
            created_at=now(),
        )
        db.add(m)
        db.commit()
        db.refresh(m)
        return {"code": 200, "message": "模型添加成功", "data": {"id": m.id, "model_code": m.model_code}}

    @app.put("/api/admin/models/{model_id}")
    @app.put("/admin/models/{model_id}")
    def update_model(model_id: int, item: ModelRegistryUpdate, user=Depends(require_admin), db: Session = Depends(get_db)):
        m = db.get(AIModelRegistry, model_id)
        if not m:
            raise HTTPException(status_code=404, detail="模型不存在")
        if item.model_name is not None:
            m.model_name = item.model_name.strip()
        if item.model_code is not None:
            m.model_code = item.model_code.strip()
        if item.provider is not None:
            m.provider = item.provider.strip()
        if item.category is not None:
            m.category = item.category.strip()
        if item.status is not None:
            m.status = item.status
        db.commit()
        return {"code": 200, "message": "模型更新成功"}

    @app.delete("/api/admin/models/{model_id}")
    @app.delete("/admin/models/{model_id}")
    def delete_model(model_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
        m = db.get(AIModelRegistry, model_id)
        if not m:
            raise HTTPException(status_code=404, detail="模型不存在")
        db.delete(m)
        db.commit()
        return {"code": 200, "message": "模型删除成功"}


    # ================= 4. Web 后台与控制中心：X 账号人设与模型独立绑定 =================
    @app.get("/api/x/personas")
    def list_personas(principal=Depends(require_operator_or_agent), db: Session = Depends(get_db)):
        items = db.execute(select(XAccountPersona).order_by(XAccountPersona.id.asc())).scalars().all()
        return {
            "code": 200,
            "data": [
                {
                    "id": p.id,
                    "account_id": p.account_id,
                    "persona_name": p.persona_name,
                    "system_prompt": p.system_prompt,
                    "custom_model": p.custom_model,
                    "temperature": p.temperature,
                    "created_at": p.created_at.isoformat() if p.created_at else None,
                    "updated_at": p.updated_at.isoformat() if p.updated_at else None,
                }
                for p in items
            ],
        }

    @app.post("/api/x/personas")
    def upsert_persona(dto: XAccountPersonaDTO, principal=Depends(require_operator_or_agent), db: Session = Depends(get_db)):
        p = db.execute(
            select(XAccountPersona).where(XAccountPersona.account_id == dto.account_id.strip())
        ).scalars().first()
        if not p:
            p = XAccountPersona(
                account_id=dto.account_id.strip(),
                persona_name=dto.persona_name or "",
                system_prompt=dto.system_prompt or "",
                custom_model=dto.custom_model or "",
                temperature=dto.temperature if dto.temperature is not None else 0.75,
                created_at=now(),
                updated_at=now(),
            )
            db.add(p)
        else:
            p.persona_name = dto.persona_name or ""
            p.system_prompt = dto.system_prompt or ""
            p.custom_model = dto.custom_model or ""
            p.temperature = dto.temperature if dto.temperature is not None else 0.75
            p.updated_at = now()
        db.commit()
        db.refresh(p)
        return {"code": 200, "message": "账号人设与模型绑定成功", "data": {"account_id": p.account_id}}

    @app.delete("/api/x/personas/{account_id}")
    def delete_persona(account_id: str, principal=Depends(require_operator_or_agent), db: Session = Depends(get_db)):
        p = db.execute(
            select(XAccountPersona).where(XAccountPersona.account_id == account_id.strip())
        ).scalars().first()
        if not p:
            raise HTTPException(status_code=404, detail="人设不存在")
        db.delete(p)
        db.commit()
        return {"code": 200, "message": "人设删除成功"}

    # ================= 5. 控制中心专属 Agent AI 代调通道（不暴露主站密钥） =================
    @app.get("/api/agent/ai/models")
    def agent_list_ai_models(agent=Depends(require_agent), db: Session = Depends(get_db)):
        init_routing_defaults(db)
        models = [
            {
                "model_name": m["model_name"],
                "model_code": m["model_code"],
                "provider": m["provider"],
                "category": m["category"],
            }
            for m in _collect_models(db)
            if m.get("status", 1) == 1
        ]
        return {
            "code": 200,
            "default_model": RUNTIME_CONFIG.get("default_model", "gpt-4o-mini"),
            "fallback_model": RUNTIME_CONFIG.get("fallback_model", "deepseek-chat"),
            "data": models,
        }

    @app.post("/api/agent/ai/generate")
    def agent_generate_ai_content(dto: AgentAIGenerateDTO, agent=Depends(require_agent), db: Session = Depends(get_db)):
        """供控制中心持 AgentToken 调用，自动按场景与目标语种代调中转站"""
        init_routing_defaults(db)
        messages = build_scenario_messages(
            scenario=dto.scenario,
            target_language=dto.target_language or "auto",
            persona_system_prompt=dto.persona_system_prompt,
            target_tweet_content=dto.target_tweet_content,
            chat_history=dto.chat_history,
            customer_latest_message=dto.customer_latest_message,
            topic=dto.topic,
        )
        try:
            content, model_used = execute_llm_with_fallback(
                messages=messages,
                account_id=dto.account_id,
                preferred_model=dto.custom_model,
                scenario_model=None,
                temperature=dto.temperature or 0.75,
                max_tokens=800,
                db=db,
            )
            return {"code": 200, "text": content, "model_used": model_used}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    # ================= 6. X 业务调用端点（鉴权 + 多场景兼容） =================
    @app.post("/api/x/generate-icebreaker")
    def generate_icebreaker(dto: GenerateIcebreakerDTO, principal=Depends(require_operator_or_agent), db: Session = Depends(get_db)):
        """自动破冰/按场景生成：自动套用三级模型路由与人设"""
        init_routing_defaults(db)
        messages = build_scenario_messages(
            scenario=dto.scenario or "dm_icebreaker",
            target_language=dto.target_language or "ja",
            persona_system_prompt=dto.persona_system_prompt,
            target_tweet_content=dto.target_tweet_content,
        )
        try:
            content, model_used = execute_llm_with_fallback(
                messages=messages,
                account_id=dto.account_id,
                preferred_model=dto.custom_model,
                scenario_model=None,
                temperature=dto.temperature or 0.75,
                max_tokens=800,
                db=db,
            )
            return {"code": 200, "text": content, "model_used": model_used}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/x/generate-reply")
    def generate_reply(dto: GenerateReplyDTO, principal=Depends(require_operator_or_agent), db: Session = Depends(get_db)):
        """自动接话：自动套用三级模型路由与上下文"""
        init_routing_defaults(db)
        messages = build_scenario_messages(
            scenario="dm_reply",
            target_language=dto.target_language or "ja",
            persona_system_prompt=dto.persona_system_prompt,
            chat_history=dto.chat_history,
            customer_latest_message=dto.customer_latest_message,
        )
        try:
            content, model_used = execute_llm_with_fallback(
                messages=messages,
                account_id=dto.account_id,
                preferred_model=dto.custom_model,
                scenario_model=None,
                temperature=dto.temperature or 0.75,
                max_tokens=800,
                db=db,
            )
            return {"code": 200, "text": content, "model_used": model_used}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

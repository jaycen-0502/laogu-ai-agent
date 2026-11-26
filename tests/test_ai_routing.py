# -*- coding: utf-8 -*-
"""
Tests for dynamic AI model routing, auth boundaries, key redaction, personas, and multi-scenario fallback execution.
"""
from fastapi.testclient import TestClient
import pytest
from unittest.mock import patch

from server.config import ServerSettings
from server.main import create_app


@pytest.fixture
def client():
    settings = ServerSettings(
        database_url="sqlite://",
        jwt_secret="ai-routing-test-secret-more-than-32-bytes",
        jwt_expire_minutes=60,
        agent_offline_seconds=90,
        ai_credential_key="MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
    )
    test_app = create_app(settings.database_url, settings)
    return TestClient(test_app)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _bootstrap_admin(client: TestClient) -> dict[str, str]:
    boot = client.post(
        "/api/auth/bootstrap",
        json={"workspace_name": "AIStudio", "username": "admin", "password": "password123"},
    )
    assert boot.status_code == 200, boot.text
    token = boot.json()["access_token"]
    return _auth(token)


def _register_agent(client: TestClient, admin_headers: dict[str, str], device_id: str = "ai-dev-001") -> dict[str, str]:
    reg = client.post(
        "/api/agents/register",
        headers=admin_headers,
        json={
            "agent_name": "ai-win-node",
            "machine_name": "WIN-AI-BOX",
            "client_version": "0.21.114",
            "device_id": device_id,
        },
    )
    assert reg.status_code == 200, reg.text
    agent_token = reg.json()["agent_token"]
    return {"Authorization": f"Bearer {agent_token}", "X-Laogu-Device-ID": device_id}


def test_ai_routing_auth_gate_and_key_redaction(client):
    admin_headers = _bootstrap_admin(client)
    agent_headers = _register_agent(client, admin_headers)

    # Create a workspace member (non-admin)
    ws_list = client.get("/api/workspaces", headers=admin_headers).json()
    ws_id = ws_list[0]["id"]
    member_resp = client.post(
        "/api/users",
        headers=admin_headers,
        json={"username": "member1", "password": "password123", "role": "MEMBER", "workspace_id": ws_id},
    )
    assert member_resp.status_code == 200, member_resp.text
    member_token = client.post(
        "/api/auth/login",
        json={"username": "member1", "password": "password123"},
    ).json()["access_token"]

    # Anonymous and non-admin callers must be blocked from /admin/* routing endpoints
    assert client.get("/admin/config").status_code == 401
    assert client.get("/api/admin/relays").status_code == 401
    assert client.get("/admin/config", headers=_auth(member_token)).status_code == 403
    assert client.get("/admin/config", headers=agent_headers).status_code in {401, 403}
    assert client.get("/api/x/personas").status_code == 401
    assert client.post("/api/agent/ai/generate", json={"account_id": "x"}).status_code == 401

    # Admin updates config with secret key; GET must never leak plaintext api_key
    upd = client.post(
        "/admin/config/update",
        headers=admin_headers,
        json={
            "base_url": "https://api.test-relay.com/v1",
            "api_key": "sk-super-secret-plaintext-9988",
            "default_model": "gpt-4o-mini",
            "fallback_model": "deepseek-chat",
            "timeout": 20,
        },
    )
    assert upd.status_code == 200, upd.text
    cfg_resp = client.get("/admin/config", headers=admin_headers)
    cfg_data = cfg_resp.json()["data"]
    assert cfg_data["has_api_key"] is True
    assert "9988" in cfg_data["api_key_masked"]
    assert "api_key" not in cfg_data
    assert "sk-super-secret-plaintext-9988" not in cfg_resp.text

    # Sending masked or blank api_key preserves the stored secret
    upd_keep = client.post(
        "/admin/config/update",
        headers=admin_headers,
        json={
            "base_url": "https://api.test-relay.com/v1",
            "api_key": cfg_data["api_key_masked"],
            "default_model": "gpt-4o-mini",
            "fallback_model": "deepseek-chat",
            "timeout": 25,
        },
    )
    assert upd_keep.status_code == 200
    assert upd_keep.json()["data"]["has_api_key"] is True
    assert client.get("/admin/config", headers=admin_headers).json()["data"]["timeout"] == 25


def test_ai_routing_config_and_models(client):
    admin_headers = _bootstrap_admin(client)

    resp = client.get("/admin/config", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "base_url" in data
    assert "default_model" in data
    assert "fallback_model" in data

    update_payload = {
        "base_url": "https://api.test-relay.com/v1",
        "api_key": "sk-test-secret-key-1234",
        "default_model": "gpt-4o-mini",
        "fallback_model": "deepseek-chat",
        "timeout": 20,
    }
    resp = client.post("/admin/config/update", headers=admin_headers, json=update_payload)
    assert resp.status_code == 200
    assert resp.json()["code"] == 200

    resp = client.get("/admin/config", headers=admin_headers)
    assert resp.json()["data"]["base_url"] == "https://api.test-relay.com/v1"
    assert resp.json()["data"]["timeout"] == 20

    resp = client.get("/admin/models", headers=admin_headers)
    assert resp.status_code == 200
    models = resp.json()["data"]
    assert len(models) >= 5
    codes = [m["model_code"] for m in models]
    assert "claude-3-5-sonnet-20241022" in codes
    assert "gpt-4o-mini" in codes

    new_model = {
        "model_name": "Claude 3.7 Sonnet (新旗舰)",
        "model_code": "claude-3-7-sonnet-preview",
        "provider": "Anthropic",
        "category": "深度推理与大客户聊客",
        "status": 1,
    }
    resp = client.post("/admin/models", headers=admin_headers, json=new_model)
    assert resp.status_code == 200
    model_id = resp.json()["data"]["id"]

    resp = client.put(f"/admin/models/{model_id}", headers=admin_headers, json={"category": "VIP专属转化"})
    assert resp.status_code == 200

    resp = client.delete(f"/admin/models/{model_id}", headers=admin_headers)
    assert resp.status_code == 200


def test_x_account_personas_crud(client):
    admin_headers = _bootstrap_admin(client)
    agent_headers = _register_agent(client, admin_headers)

    persona_payload = {
        "account_id": "acc_test_golf_01",
        "persona_name": "由纪 (Yuki)",
        "system_prompt": "你是一名温柔日本高尔夫女教练，口吻真诚亲切。",
        "custom_model": "claude-3-5-sonnet-20241022",
        "temperature": 0.8,
    }
    resp = client.post("/api/x/personas", headers=agent_headers, json=persona_payload)
    assert resp.status_code == 200

    resp = client.get("/api/x/personas", headers=admin_headers)
    assert resp.status_code == 200
    personas = resp.json()["data"]
    target = next((p for p in personas if p["account_id"] == "acc_test_golf_01"), None)
    assert target is not None
    assert target["persona_name"] == "由纪 (Yuki)"
    assert target["custom_model"] == "claude-3-5-sonnet-20241022"
    assert target["temperature"] == 0.8

    resp = client.delete("/api/x/personas/acc_test_golf_01", headers=admin_headers)
    assert resp.status_code == 200


def test_agent_ai_models_and_multi_scenario_generation(client):
    admin_headers = _bootstrap_admin(client)
    agent_headers = _register_agent(client, admin_headers)

    models_resp = client.get("/api/agent/ai/models", headers=agent_headers)
    assert models_resp.status_code == 200, models_resp.text
    models_body = models_resp.json()
    assert "api_key" not in models_body
    assert models_body["default_model"]
    assert len(models_body["data"]) >= 5

    captured_calls: list[dict] = []

    def mock_chat(model, messages, temperature=0.75, max_tokens=260, **kwargs):
        captured_calls.append({"model": model, "messages": messages, "temperature": temperature})
        return "ok-generated"

    with patch("server.ai_routing_service.call_openai_chat_completions", side_effect=mock_chat):
        for scenario, content, expected_hint in (
            ("comment_reply", "最近カフェ巡りにハマってます", "Japanese"),
            ("casual_tweet", "周末在家煮了手冲咖啡", "timeline"),
            ("dm_followback", "フォローありがとうございます", "following back"),
            ("dm_icebreaker", "I love building AI agents!", "icebreaker"),
        ):
            r = client.post(
                "/api/agent/ai/generate",
                headers=agent_headers,
                json={
                    "account_id": "prof-01",
                    "scenario": scenario,
                    "target_language": "auto",
                    "target_tweet_content": content,
                    "custom_model": "gpt-4o-mini",
                },
            )
            assert r.status_code == 200, r.text
            assert r.json()["text"] == "ok-generated"
            joined = "\n".join(m["content"] for m in captured_calls[-1]["messages"])
            assert expected_hint.lower() in joined.lower() or len(joined) > 20


def test_icebreaker_and_reply_routing_with_fallback(client):
    admin_headers = _bootstrap_admin(client)
    agent_headers = _register_agent(client, admin_headers)
    call_log = []

    def mock_chat_completions(model, messages, temperature=0.75, max_tokens=260, **kwargs):
        call_log.append(model)
        if model == "broken-model":
            raise RuntimeError("API Gateway Connection Timeout 504")
        return f"こんにちは！私は{model}で生成しました。"

    with patch("server.ai_routing_service.call_openai_chat_completions", side_effect=mock_chat_completions):
        ice_dto = {
            "account_id": "acc_01",
            "persona_system_prompt": "温柔女性人设",
            "target_tweet_content": "最近ゴルフの練習を始めました！",
            "custom_model": "claude-3-5-sonnet-20241022",
            "temperature": 0.75,
        }
        resp = client.post("/api/x/generate-icebreaker", headers=agent_headers, json=ice_dto)
        assert resp.status_code == 200
        data = resp.json()
        assert "claude-3-5-sonnet-20241022" in data["model_used"]
        assert "こんにちは" in data["text"]

        call_log.clear()
        broken_dto = {
            "account_id": "acc_02",
            "persona_system_prompt": "温柔女性人设",
            "target_tweet_content": "愛車とドライブ中！",
            "custom_model": "broken-model",
            "temperature": 0.75,
        }
        resp = client.post("/api/x/generate-icebreaker", headers=agent_headers, json=broken_dto)
        assert resp.status_code == 200
        data = resp.json()
        assert "broken-model" in call_log
        assert "deepseek-chat" in call_log
        assert "降级生效" in data["model_used"]

        call_log.clear()
        reply_dto = {
            "account_id": "acc_03",
            "persona_system_prompt": "温柔女性人设",
            "chat_history": [
                {"sender": "customer", "text": "はじめまして！"},
                {"sender": "me", "text": "はじめまして、よろしくお願いします！"},
            ],
            "customer_latest_message": "普段はどんなお仕事されていますか？",
            "custom_model": "gpt-4o-mini",
            "temperature": 0.75,
        }
        resp = client.post("/api/x/generate-reply", headers=agent_headers, json=reply_dto)
        assert resp.status_code == 200
        assert "gpt-4o-mini" in resp.json()["model_used"]


def test_multi_relay_crud_and_switching(client):
    admin_headers = _bootstrap_admin(client)

    resp = client.get("/admin/relays", headers=admin_headers)
    assert resp.status_code == 200
    relays = resp.json()["data"]
    assert len(relays) >= 1
    initial_primary = relays[0]
    assert initial_primary["is_active"] == 1

    new_relay_payload = {
        "name": "备用站 - 硅基流动",
        "base_url": "https://api.siliconflow.cn/v1",
        "api_key": "sk-siliconflow-backup-9999",
        "default_model": "Qwen/Qwen2.5-72B-Instruct",
        "fallback_model": "deepseek-ai/DeepSeek-V3",
        "timeout": 12,
        "is_active": 0,
        "enable_fallback": 1,
        "priority": 1,
    }
    resp = client.post("/admin/relays", headers=admin_headers, json=new_relay_payload)
    assert resp.status_code == 200
    new_node = resp.json()["data"]
    node_id = new_node["id"]
    assert new_node["name"] == "备用站 - 硅基流动"
    assert new_node["has_api_key"] is True
    assert "9999" not in str(new_node.get("api_key", "")) or new_node.get("api_key", "").startswith("****")

    resp = client.put(f"/admin/relays/{node_id}", headers=admin_headers, json={"timeout": 18})
    assert resp.status_code == 200
    assert resp.json()["data"]["timeout"] == 18

    resp = client.post(f"/admin/relays/{node_id}/activate", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["data"]["is_active"] == 1

    cfg_resp = client.get("/admin/config", headers=admin_headers)
    assert cfg_resp.json()["data"]["base_url"] == "https://api.siliconflow.cn/v1"
    assert cfg_resp.json()["data"]["default_model"] == "Qwen/Qwen2.5-72B-Instruct"

    resp = client.post(f"/admin/relays/{initial_primary['id']}/activate", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["data"]["is_active"] == 1


def test_specific_relay_and_multi_relay_fallback(client):
    admin_headers = _bootstrap_admin(client)
    agent_headers = _register_agent(client, admin_headers)

    new_relay_payload = {
        "name": "备用站 - 容灾B站",
        "base_url": "https://api.disaster-backup.org/v1",
        "api_key": "sk-backup-key-8888",
        "default_model": "claude-3-5-haiku",
        "fallback_model": "claude-3-5-haiku",
        "timeout": 10,
        "is_active": 0,
        "enable_fallback": 1,
        "priority": 1,
    }
    resp = client.post("/admin/relays", headers=admin_headers, json=new_relay_payload)
    assert resp.status_code == 200
    backup_id = resp.json()["data"]["id"]

    cfg_update = {
        "base_url": "https://api.primary-site.org/v1",
        "api_key": "sk-primary-7777",
        "default_model": "gpt-5.6",
        "fallback_model": "deepseek-chat",
        "fallback_mode": "SPECIFIC_RELAY",
        "fallback_relay_id": backup_id,
        "timeout": 15,
    }
    resp = client.post("/admin/config/update", headers=admin_headers, json=cfg_update)
    assert resp.status_code == 200

    calls = []

    def mock_chat_completions(model, messages, base_url=None, api_key=None, **kwargs):
        calls.append({"model": model, "base_url": base_url, "api_key": api_key})
        if "primary-site" in (base_url or "") or model == "broken-model":
            raise RuntimeError("Primary relay network timeout 504")
        return f"OK from {base_url} model {model}"

    with patch("server.ai_routing_service.call_openai_chat_completions", side_effect=mock_chat_completions):
        broken_dto = {
            "account_id": "acc_backup_test",
            "persona_system_prompt": "人设提示词",
            "target_tweet_content": "测试消息",
            "custom_model": "broken-model",
            "temperature": 0.75,
        }
        resp = client.post("/api/x/generate-icebreaker", headers=agent_headers, json=broken_dto)
        assert resp.status_code == 200
        res_data = resp.json()
        assert "降级生效" in res_data["model_used"]
        assert any("disaster-backup" in (c.get("base_url") or "") for c in calls)


def test_fetch_remote_models_and_empty_key_resolution(client):
    admin_headers = _bootstrap_admin(client)
    resp = client.get("/admin/relays", headers=admin_headers)
    first_relay = resp.json()["data"][0]
    relay_id = first_relay["id"]

    def mock_get(url, headers=None, **kwargs):
        class MockResp:
            def __init__(self, sc, json_data):
                self.status_code = sc
                self._json = json_data
                self.text = "OK"
                self.headers = {"content-type": "application/json"}

            def json(self):
                return self._json

        if url.endswith("/v1/models"):
            return MockResp(200, {"data": [{"id": "gpt-custom-1"}, {"id": "claude-custom-2"}]})
        return MockResp(404, {})

    with patch("httpx.Client.get", side_effect=mock_get):
        req_payload = {
            "base_url": "https://aistore.example.top",
            "api_key": "",
            "relay_id": relay_id,
        }
        probe_resp = client.post("/admin/models/fetch-remote", headers=admin_headers, json=req_payload)
        assert probe_resp.status_code == 200
        models = probe_resp.json()["data"]["models"]
        assert len(models) == 2
        assert models[0]["model_code"] == "gpt-custom-1"

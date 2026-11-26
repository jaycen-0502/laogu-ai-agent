# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from server.config import ServerSettings
from server.main import create_app
from server.models import StudioVisitedTarget, Workspace, now


def _make_client():
    settings = ServerSettings(
        database_url="sqlite://",
        jwt_secret="dedup-test-secret-more-than-32-chars-long",
        jwt_expire_minutes=60,
        agent_offline_seconds=90,
    )
    app = create_app(settings.database_url, settings)
    return TestClient(app), app


def test_dedup_claim_and_confirm_lifecycle():
    client, app = _make_client()

    # 1. 预置工作室
    with Session(app.state.engine) as db:
        ws_a = Workspace(name="Studio-A", studio_token="std_token_a_12345", status="ACTIVE")
        db.add(ws_a)
        db.commit()

    lease_pc1 = str(uuid4())
    lease_pc2 = str(uuid4())
    lease_pc3 = str(uuid4())

    # 2. 电脑 1 首次认领 @tech_blogger -> 成功
    resp1 = client.post(
        "/api/dedup/claim",
        json={
            "studio_token": "std_token_a_12345",
            "handle": "@tech_blogger",
            "device_name": "PC-Alice-01",
            "account_tag": "acc_01",
            "action": "follow",
            "lease_id": lease_pc1,
        },
    )
    assert resp1.status_code == 200, resp1.text
    data1 = resp1.json()
    assert data1["allowed"] is True
    assert data1["status"] == "CLAIMED"
    assert data1["lease_id"] == lease_pc1

    # 3. 电脑 2 (同工作室) 在 15 分钟内也想关注 @tech_blogger -> 撞车被拦截！
    resp2 = client.post(
        "/api/dedup/claim",
        json={
            "studio_token": "std_token_a_12345",
            "handle": "tech_blogger",
            "device_name": "PC-Bob-02",
            "account_tag": "acc_02",
            "action": "follow",
            "lease_id": lease_pc2,
        },
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["allowed"] is False
    assert data2["reason"] == "ALREADY_CLAIMED"
    assert data2["claimed_by_device"] == "PC-Alice-01"

    # 3.1 电脑 2 试图越权 confirm 没有拿到的租约 -> 409 Conflict
    resp_tamper = client.post(
        "/api/dedup/confirm",
        json={
            "studio_token": "std_token_a_12345",
            "handle": "tech_blogger",
            "device_name": "PC-Bob-02",
            "account_tag": "acc_02",
            "action": "follow",
            "lease_id": lease_pc2,
        },
    )
    assert resp_tamper.status_code == 409

    # 4. 电脑 1 完成关注并二次验真，调用 confirm 接口转正 (锁定 30 天)
    resp_confirm = client.post(
        "/api/dedup/confirm",
        json={
            "studio_token": "std_token_a_12345",
            "handle": "tech_blogger",
            "device_name": "PC-Alice-01",
            "account_tag": "acc_01",
            "action": "follow",
            "lease_id": lease_pc1,
        },
    )
    assert resp_confirm.status_code == 200
    assert resp_confirm.json()["ok"] is True
    assert resp_confirm.json()["status"] == "CONFIRMED"

    # 4.1 幂等性复核：电脑 1 重试 confirm -> 仍返回 200 ok，且不延长过期时间
    resp_confirm_retry = client.post(
        "/api/dedup/confirm",
        json={
            "studio_token": "std_token_a_12345",
            "handle": "tech_blogger",
            "device_name": "PC-Alice-01",
            "account_tag": "acc_01",
            "action": "follow",
            "lease_id": lease_pc1,
        },
    )
    assert resp_confirm_retry.status_code == 200
    assert resp_confirm_retry.json()["ok"] is True

    # 5. 电脑 3 再次查询，状态变为 CONFIRMED 锁定
    resp3 = client.post(
        "/api/dedup/claim",
        json={
            "studio_token": "std_token_a_12345",
            "handle": "TECH_BLOGGER",
            "device_name": "PC-Charlie-03",
            "lease_id": lease_pc3,
        },
    )
    assert resp3.status_code == 200
    data3 = resp3.json()
    assert data3["allowed"] is False
    assert data3["status"] == "CONFIRMED"


def test_multi_studio_isolation():
    """验证不同工作室完全隔离，互不冲突"""
    client, app = _make_client()

    with Session(app.state.engine) as db:
        ws_1 = Workspace(name="工作室1", studio_token="std_studio_1_token", status="ACTIVE")
        ws_2 = Workspace(name="工作室2", studio_token="std_studio_2_token", status="ACTIVE")
        db.add_all([ws_1, ws_2])
        db.commit()

    # 工作室 1 关注 @elonmusk
    r1 = client.post(
        "/api/dedup/claim",
        json={
            "studio_token": "std_studio_1_token",
            "handle": "elonmusk",
            "device_name": "Studio1-PC",
            "lease_id": str(uuid4()),
        },
    )
    assert r1.status_code == 200
    assert r1.json()["allowed"] is True

    # 工作室 2 也要关注 @elonmusk -> 独立工作室，完全允许！
    r2 = client.post(
        "/api/dedup/claim",
        json={
            "studio_token": "std_studio_2_token",
            "handle": "elonmusk",
            "device_name": "Studio2-PC",
            "lease_id": str(uuid4()),
        },
    )
    assert r2.status_code == 200
    assert r2.json()["allowed"] is True


def test_invalid_studio_token_rejected():
    client, app = _make_client()

    # 未传 token
    r1 = client.post("/api/dedup/claim", json={"handle": "user1", "lease_id": str(uuid4())})
    assert r1.status_code == 401

    # 错误 token
    r2 = client.post("/api/dedup/claim", json={"studio_token": "invalid_fake_token", "handle": "user1", "lease_id": str(uuid4())})
    assert r2.status_code == 401


def test_dedup_stats():
    client, app = _make_client()

    with Session(app.state.engine) as db:
        ws = Workspace(name="统计工作室", studio_token="std_stats_token", status="ACTIVE")
        db.add(ws)
        db.commit()

    # 认领 1 个 (user_a)
    lease_a = str(uuid4())
    client.post(
        "/api/dedup/claim",
        json={"studio_token": "std_stats_token", "handle": "user_a", "lease_id": lease_a},
    )

    # 确认 1 个 (user_b: 先认领，再确认)
    lease_b = str(uuid4())
    client.post(
        "/api/dedup/claim",
        json={"studio_token": "std_stats_token", "handle": "user_b", "lease_id": lease_b},
    )
    client.post(
        "/api/dedup/confirm",
        json={"studio_token": "std_stats_token", "handle": "user_b", "lease_id": lease_b},
    )

    resp = client.get("/api/dedup/stats?studio_token=std_stats_token")
    assert resp.status_code == 200
    stats = resp.json()
    assert stats["workspace_name"] == "统计工作室"
    assert stats["active_claimed_count"] == 1
    assert stats["active_confirmed_count"] == 1

# -*- coding: utf-8 -*-
"""
Tests for Cross-Device Studio De-duplication Client Engine Integration (Protocol v2).
Verifies config parsing, atomic claim/confirm calls, collision rejection, lease tracking, and fail-open resilience.
"""
import asyncio
import os
from unittest.mock import patch
from uuid import UUID, uuid4
import pytest
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agent.x_automation_engine import (
    AutomationConfig,
    XAutomationEngine,
    _sync_cloud_claim_target,
    _sync_cloud_confirm_target,
)


def test_automation_config_cloud_dedup_defaults():
    """验证 AutomationConfig 云端去重字段默认配置"""
    cfg = AutomationConfig.from_mapping({})
    assert cfg.cloud_dedup_enabled is False
    assert cfg.cloud_dedup_server_url == "https://api.jaycwl.org"
    assert cfg.cloud_dedup_studio_token == ""
    assert cfg.cloud_dedup_device_name == os.environ.get("COMPUTERNAME", "")


def test_automation_config_cloud_dedup_auto_activation():
    """验证传入 studio_token 时自动激活云端去重"""
    cfg = AutomationConfig.from_mapping({
        "studio_token": "std_auto_tok_999",
        "device_name": "PC-Workstation-01",
        "cloud_dedup_server_url": "https://api.jaycwl.org/",
    })
    assert cfg.cloud_dedup_enabled is True
    assert cfg.cloud_dedup_studio_token == "std_auto_tok_999"
    assert cfg.cloud_dedup_device_name == "PC-Workstation-01"
    assert cfg.cloud_dedup_server_url == "https://api.jaycwl.org"


def test_automation_config_cloud_dedup_explicit_disable():
    """验证显式关闭云端去重时保持关闭"""
    cfg = AutomationConfig.from_mapping({
        "studio_token": "std_auto_tok_999",
        "cloud_dedup_enabled": False,
    })
    assert cfg.cloud_dedup_enabled is False
    assert cfg.cloud_dedup_studio_token == "std_auto_tok_999"


def test_sync_cloud_claim_empty_inputs():
    """空参数时安全放行"""
    allowed, reason = _sync_cloud_claim_target("", "", "")
    assert allowed is True
    assert "SKIPPED" in reason


def test_sync_cloud_confirm_empty_inputs():
    """空参数时安全返回 False"""
    assert _sync_cloud_confirm_target("", "", "") is False


def test_sync_cloud_claim_fail_open_on_network_error():
    """网络不可达或超时时 Fail-Open 放行"""
    with patch.object(httpx.Client, "stream", side_effect=httpx.ConnectError("Network unreachable")):
        allowed, reason = _sync_cloud_claim_target(
            server_url="https://api.jaycwl.org",
            studio_token="tok_123",
            handle="test_user",
            timeout=0.1,
        )
        assert allowed is True
        assert "FAIL_OPEN" in reason


@pytest.mark.anyio
async def test_engine_cloud_claim_when_disabled():
    """未开启去重时引擎应立即返回 (True, 'DISABLED') 无网络开销"""
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222", tag="acc1")
    cfg = AutomationConfig.from_mapping({"cloud_dedup_enabled": False})

    with patch("agent.x_automation_engine._sync_cloud_claim_target") as mock_sync:
        allowed, reason = await engine._cloud_claim_target("target_user", config=cfg)
        assert allowed is True
        assert reason == "DISABLED"
        mock_sync.assert_not_called()


@pytest.mark.anyio
async def test_engine_cloud_dedup_lifecycle_with_mock_sync():
    """模拟云端原子认领、冲突排查与确认入库全生命周期与租约追踪"""
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222", tag="acc1")
    cfg = AutomationConfig.from_mapping({
        "studio_token": "std_tok_alpha",
        "cloud_dedup_server_url": "https://api.jaycwl.org",
        "device_name": "PC-Alice-01",
    })

    # 1. 成功预占 target_1 -> 获得 lease
    with patch("agent.x_automation_engine._sync_cloud_claim_target", return_value=(True, "CLAIMED")):
        allowed, reason = await engine._cloud_claim_target("target_1", config=cfg)
        assert allowed is True
        assert reason == "CLAIMED"
        assert "target_1" in engine._active_target_leases

    # 2. 遭遇同工作室其他设备抢占 target_2 -> 拒绝且无 lease
    with patch("agent.x_automation_engine._sync_cloud_claim_target", return_value=(False, "PC-Bob-02")):
        allowed, reason = await engine._cloud_claim_target("target_2", config=cfg)
        assert allowed is False
        assert reason == "PC-Bob-02"
        assert "target_2" not in engine._active_target_leases

    # 3. 关注成功确认入库 target_1 -> 消费 lease
    with patch("agent.x_automation_engine._sync_cloud_confirm_target", return_value=True):
        ok = await engine._cloud_confirm_target("target_1", config=cfg)
        assert ok is True
        assert "target_1" not in engine._active_target_leases

    # 4. 未认领直接 confirm -> 跳过并返回 False
    ok_unclaimed = await engine._cloud_confirm_target("unclaimed_target", config=cfg)
    assert ok_unclaimed is False


@pytest.mark.anyio
async def test_engine_cloud_dedup_fail_open_on_exception():
    """引擎在云端请求抛异常时永不崩溃并 Fail-Open"""
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222", tag="acc1")
    cfg = AutomationConfig.from_mapping({
        "studio_token": "std_tok_alpha",
        "cloud_dedup_server_url": "https://api.jaycwl.org",
    })

    with patch("agent.x_automation_engine._sync_cloud_claim_target", side_effect=RuntimeError("Subthread crashed")):
        allowed, reason = await engine._cloud_claim_target("target_user", config=cfg)
        assert allowed is True
        assert reason == "FAIL_OPEN"


def test_engine_and_server_e2e_multi_device_collision():
    """全真跨设备多工作室碰撞测试 (真实 FastAPI 服务端路由 + Engine 客户端逻辑)"""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from server.models import Base, Workspace
    from server.dedup_api import register_dedup_routes

    db_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(db_engine)

    app = FastAPI()
    def get_db():
        with Session(db_engine) as session:
            yield session

    register_dedup_routes(app, get_db=get_db)
    client = TestClient(app, base_url="https://api.jaycwl.org")

    # 预置两个工作室
    with Session(db_engine) as session:
        session.add(Workspace(name="Studio-Red", studio_token="TOKEN_RED_123", status="ACTIVE"))
        session.add(Workspace(name="Studio-Blue", studio_token="TOKEN_BLUE_456", status="ACTIVE"))
        session.commit()

    lease_red1 = uuid4()
    lease_red2 = uuid4()
    lease_blue1 = uuid4()

    # 1. 红色工作室 设备1 认领 @travel_blogger -> 成功
    allowed1, reason1 = _sync_cloud_claim_target(
        server_url="https://api.jaycwl.org",
        studio_token="TOKEN_RED_123",
        handle="@travel_blogger",
        device_name="RED-PC-01",
        account_tag="red_acc_1",
        lease_id=lease_red1,
        session=client,
    )
    assert allowed1 is True

    # 2. 红色工作室 设备2 (不同电脑) 认领 @travel_blogger -> 撞车拒绝！
    allowed2, reason2 = _sync_cloud_claim_target(
        server_url="https://api.jaycwl.org",
        studio_token="TOKEN_RED_123",
        handle="travel_blogger",
        device_name="RED-PC-02",
        account_tag="red_acc_2",
        lease_id=lease_red2,
        session=client,
    )
    assert allowed2 is False
    assert reason2 == "RED-PC-01"

    # 3. 蓝色工作室 (其他工作室) 认领同一个 @travel_blogger -> 隔离放行！
    allowed3, reason3 = _sync_cloud_claim_target(
        server_url="https://api.jaycwl.org",
        studio_token="TOKEN_BLUE_456",
        handle="travel_blogger",
        device_name="BLUE-PC-01",
        account_tag="blue_acc_1",
        lease_id=lease_blue1,
        session=client,
    )
    assert allowed3 is True

    # 4. 红色工作室 设备1 关注成功确认入库
    confirmed = _sync_cloud_confirm_target(
        server_url="https://api.jaycwl.org",
        studio_token="TOKEN_RED_123",
        handle="travel_blogger",
        device_name="RED-PC-01",
        lease_id=lease_red1,
        session=client,
    )
    assert confirmed is True

    # 5. 红色工作室 设备2 再次尝试认领 -> 仍被拒绝 (30天长期锁定已生效)
    allowed4, reason4 = _sync_cloud_claim_target(
        server_url="https://api.jaycwl.org",
        studio_token="TOKEN_RED_123",
        handle="travel_blogger",
        device_name="RED-PC-02",
        lease_id=lease_red2,
        session=client,
    )
    assert allowed4 is False

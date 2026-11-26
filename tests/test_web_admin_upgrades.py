# -*- coding: utf-8 -*-
"""Regression tests for Web Admin and Control Center integration upgrades."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from types import SimpleNamespace
import zipfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient

from desktop.controller import DesktopController
from server.config import ServerSettings
from server.main import create_app
from server.models import Agent, AppRelease, License, Profile, StudioVisitedTarget


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _make_client(**settings_overrides) -> TestClient:
    settings = ServerSettings(
        database_url="sqlite://",
        jwt_secret="web-admin-upgrades-secret-more-than-32-bytes",
        jwt_expire_minutes=60,
        agent_offline_seconds=90,
        **settings_overrides,
    )
    return TestClient(create_app(settings.database_url, settings))


def _bootstrap(client: TestClient) -> tuple[str, str, str]:
    boot = client.post(
        "/api/auth/bootstrap",
        json={"workspace_name": "Studio", "username": "admin", "password": "password123"},
    ).json()
    return boot["access_token"], boot["workspace_id"], boot["user_id"]


def test_expired_license_reports_expired_status():
    client = _make_client()
    token, _, user_id = _bootstrap(client)
    now_utc = datetime.now(timezone.utc)
    with client.app.state.SessionLocal() as db:
        db.add(License(
            license_id="lic-expired-01",
            customer="Demo",
            issued_at=now_utc - timedelta(days=40),
            expires_at=now_utc - timedelta(days=2),
            features=["automation.run"],
            activation_code_hash="hash-expired-test-01",
            status="ACTIVE",
            offline_grace_days=7,
            created_by=user_id,
        ))
        db.commit()
    rows = client.get("/api/license/status", headers=_auth(token)).json()
    target = next(item for item in rows if item["license_id"] == "lic-expired-01")
    assert target["status"] == "EXPIRED"


def test_offline_agent_masks_ghost_running_profiles_and_detects_proxy_clusters():
    client = _make_client()
    token, ws_id, _ = _bootstrap(client)
    stale_hb = datetime.now(timezone.utc) - timedelta(hours=2)
    with client.app.state.SessionLocal() as db:
        agent = Agent(
            workspace_id=ws_id,
            agent_name="Offline-Box",
            machine_name="OFFLINE-01",
            client_version="0.21.110",
            status="ONLINE",
            last_heartbeat=stale_hb,
            profile_count=2,
        )
        db.add(agent)
        db.flush()
        db.add_all([
            Profile(workspace_id=ws_id, agent_id=agent.id, profile_id="p-1", x_username="@u1", status="RUNNING", exit_ip="1.2.3.4"),
            Profile(workspace_id=ws_id, agent_id=agent.id, profile_id="p-2", x_username="@u2", status="RUNNING", exit_ip="1.2.3.4"),
            Profile(workspace_id=ws_id, agent_id=agent.id, profile_id="p-3", x_username="@u3", status="STOPPED", exit_ip="1.2.3.4"),
            Profile(workspace_id=ws_id, agent_id=agent.id, profile_id="p-4", x_username="@u4", status="STOPPED", exit_ip="1.2.3.4"),
            Profile(workspace_id=ws_id, agent_id=agent.id, profile_id="p-5", x_username="@u5", status="STOPPED", exit_ip="1.2.3.4"),
        ])
        db.commit()
        p1_id = db.query(Profile).filter(Profile.profile_id == "p-1").one().id

    overview = client.get("/api/control/overview", headers=_auth(token)).json()
    p1 = next(item for item in overview["profiles"] if item["profile_id"] == "p-1")
    assert p1["browser_status"] == "OFFLINE"
    assert p1["raw_browser_status"] == "RUNNING"
    assert len(overview["proxy_ip_clusters"]) == 1
    assert overview["proxy_ip_clusters"][0]["endpoint"] == "1.2.3.4"
    assert overview["proxy_ip_clusters"][0]["count"] == 5
    assert overview["proxy_ip_clusters"][0]["high_risk"] is True

    detail = client.get(f"/api/control/profiles/{p1_id}", headers=_auth(token)).json()
    assert detail["profile"]["browser_status"] == "OFFLINE"
    assert detail["profile"]["raw_browser_status"] == "RUNNING"

    agents_list = client.get("/api/agents", headers=_auth(token)).json()
    assert agents_list[0]["synced_profile_count"] == 5
    assert agents_list[0]["profile_count"] == 2


def test_release_toggle_and_agent_version_distribution(tmp_path):
    client = _make_client()
    token, ws_id, user_id = _bootstrap(client)
    now_utc = datetime.now(timezone.utc)
    pkg = tmp_path / "dummy.zip"
    pkg.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
    with client.app.state.SessionLocal() as db:
        db.add(AppRelease(
            version="0.21.115",
            channel="stable",
            release_notes="test release",
            package_filename="dummy.zip",
            package_path=str(pkg),
            file_size=22,
            sha256="a" * 64,
            is_mandatory=False,
            is_active=True,
            package_deleted=False,
            created_by=user_id,
        ))
        db.add(Agent(
            workspace_id=ws_id,
            agent_name="Ver-Node",
            machine_name="VER-01",
            client_version="0.21.114",
            status="ONLINE",
            last_heartbeat=now_utc,
        ))
        db.commit()

    listed = client.get("/api/admin/releases", headers=_auth(token)).json()
    assert listed["agent_versions"] == [{"version": "0.21.114", "total": 1, "online": 1}]

    toggled = client.post("/api/admin/releases/0.21.115/toggle?channel=stable", headers=_auth(token))
    assert toggled.status_code == 200
    assert toggled.json()["is_active"] is False

    check = client.get("/api/v1/app/check-update?current_version=0.21.100&channel=stable").json()
    assert check["has_update"] is False


def test_workspace_studio_token_rotate_and_dedup_stats_prune():
    client = _make_client()
    token, ws_id, _ = _bootstrap(client)
    detail = client.get(f"/api/workspaces/{ws_id}", headers=_auth(token)).json()
    old_token = detail["studio_token"]
    assert old_token

    now_utc = datetime.now(timezone.utc)
    with client.app.state.SessionLocal() as db:
        db.add_all([
            StudioVisitedTarget(
                workspace_id=ws_id,
                target_handle="active_one",
                operator_device="pc1",
                status="CONFIRMED",
                claimed_at=now_utc,
                expires_at=now_utc + timedelta(days=20),
            ),
            StudioVisitedTarget(
                workspace_id=ws_id,
                target_handle="expired_one",
                operator_device="pc1",
                status="CONFIRMED",
                claimed_at=now_utc - timedelta(days=40),
                expires_at=now_utc - timedelta(days=5),
            ),
        ])
        db.commit()

    stats = client.get(f"/api/workspaces/{ws_id}/dedup-stats", headers=_auth(token)).json()
    assert stats["active_confirmed_count"] == 1
    assert stats["expired_count"] == 1

    pruned = client.post(f"/api/workspaces/{ws_id}/dedup-prune", headers=_auth(token)).json()
    assert pruned["deleted"] == 1
    assert pruned["stats"]["expired_count"] == 0
    assert pruned["stats"]["active_confirmed_count"] == 1

    rotated = client.post(f"/api/workspaces/{ws_id}/studio-token/rotate", headers=_auth(token)).json()
    assert rotated["studio_token"] != old_token
    assert rotated["studio_token"].startswith("std_")


def test_engine_publish_allows_payload_over_1mb():
    client = _make_client(max_request_bytes=1024 * 1024)
    token, _, _ = _bootstrap(client)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("agent/__init__.py", "")
        zf.writestr("agent/big_asset.bin", b"A" * (1200 * 1024))
    archive_bytes = buf.getvalue()
    assert len(archive_bytes) > 1024 * 1024

    resp = client.post(
        "/api/admin/engine/publish?engine_id=big-pack&name=BigPack&version=1.0.1",
        headers=_auth(token),
        content=archive_bytes,
    )
    assert resp.status_code != 413, resp.text


def test_desktop_controller_uses_agent_models_endpoint():
    called: list[str] = []

    class FakeServerClient:
        agent_id = "agent-1"

        def list_ai_models(self):
            called.append("list_ai_models")
            return [{"model_name": "GPT-4o Mini", "model_code": "gpt-4o-mini", "provider": "OpenAI", "status": 1}]

    fake_self = SimpleNamespace(
        settings=SimpleNamespace(server_url="https://api.jaycwl.org"),
        agent_service=SimpleNamespace(server_client=FakeServerClient()),
    )
    result = DesktopController.get_available_ai_models(fake_self)
    assert called == ["list_ai_models"]
    assert any(item["model_code"] == "gpt-4o-mini" for item in result)

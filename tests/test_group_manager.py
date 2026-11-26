# -*- coding: utf-8 -*-
import pytest
from dataclasses import dataclass
from pathlib import Path
from agent.group_manager import ProfileGroupStore, GroupRecord


@dataclass
class DummyAccount:
    profile_id: str
    profile_name: str
    proxy_name: str = ""
    proxy_host: str = ""
    proxy_port: str = ""


def test_custom_groups_crud_and_persistence(tmp_path: Path):
    store_path = tmp_path / "profile_groups.json"
    store = ProfileGroupStore(store_path)

    # 1. Create custom group
    grp = store.create_group("主力矩阵组")
    assert grp.name == "主力矩阵组"
    assert grp.group_id.startswith("grp_")
    assert grp.is_custom is True

    # 2. List groups
    groups = store.list_custom_groups()
    assert len(groups) == 1
    assert groups[0].group_id == grp.group_id

    # 3. Assign profile
    store.assign_profile("profile_1", grp.group_id)
    assert store.get_assigned_group_id("profile_1") == grp.group_id

    # 4. Persistence reload
    store_reloaded = ProfileGroupStore(store_path)
    assert len(store_reloaded.list_custom_groups()) == 1
    assert store_reloaded.get_assigned_group_id("profile_1") == grp.group_id

    # 5. Rename
    store.rename_group(grp.group_id, "超级VIP组")
    assert store.list_custom_groups()[0].name == "超级VIP组"

    # 6. Delete
    deleted = store.delete_group(grp.group_id)
    assert deleted is True
    assert len(store.list_custom_groups()) == 0
    assert store.get_assigned_group_id("profile_1") is None


def test_dual_mode_clustering(tmp_path: Path):
    store_path = tmp_path / "profile_groups.json"
    store = ProfileGroupStore(store_path)

    custom_grp = store.create_group("手工重点组")
    store.assign_profile("p_vip", custom_grp.group_id)

    accounts = [
        DummyAccount("p_vip", "VIP账号", "日本01"),      # Assigned to custom group
        DummyAccount("p_jp1", "日本账号1", "日本01"),    # Should auto-cluster to 节点: 日本01
        DummyAccount("p_jp2", "日本账号2", "日本01"),    # Should auto-cluster to 节点: 日本01
        DummyAccount("p_hk", "香港账号", "香港02"),      # Should auto-cluster to 节点: 香港02
        DummyAccount("p_dir", "直连账号", "直连"),        # Should cluster to 🌐 直连 / 本地网络
        DummyAccount("p_none", "无代理账号", ""),        # Should cluster to 🌐 直连 / 本地网络
    ]

    clusters = store.cluster_accounts(accounts)

    # We expect:
    # 1. 手工重点组 (1 account: p_vip)
    # 2. 节点: 日本01 (2 accounts: p_jp1, p_jp2)
    # 3. 节点: 香港02 (1 account: p_hk)
    # 4. 🌐 直连 / 本地网络 (2 accounts: p_dir, p_none)
    cluster_map = {c["name"]: c for c in clusters}

    assert "手工重点组" in cluster_map
    assert cluster_map["手工重点组"]["count"] == 1
    assert cluster_map["手工重点组"]["records"][0].profile_id == "p_vip"

    assert "节点: 日本01" in cluster_map
    assert cluster_map["节点: 日本01"]["count"] == 2
    jp_ids = {r.profile_id for r in cluster_map["节点: 日本01"]["records"]}
    assert jp_ids == {"p_jp1", "p_jp2"}

    assert "节点: 香港02" in cluster_map
    assert cluster_map["节点: 香港02"]["count"] == 1

    assert "🌐 直连 / 本地网络" in cluster_map
    assert cluster_map["🌐 直连 / 本地网络"]["count"] == 2


def test_collapse_state_persistence(tmp_path: Path):
    store_path = tmp_path / "profile_groups.json"
    store = ProfileGroupStore(store_path)

    assert store.is_group_collapsed("grp_1") is False
    store.set_group_collapsed("grp_1", True)
    assert store.is_group_collapsed("grp_1") is True

    # Reload
    store2 = ProfileGroupStore(store_path)
    assert store2.is_group_collapsed("grp_1") is True

    store2.set_group_collapsed("grp_1", False)
    assert store2.is_group_collapsed("grp_1") is False


def test_rename_duplicate_validation(tmp_path: Path):
    store = ProfileGroupStore(tmp_path / "groups.json")
    g1 = store.create_group("欧美区")
    g2 = store.create_group("亚太区")

    with pytest.raises(ValueError, match="分组名称已存在"):
        store.rename_group(g2.group_id, "欧美区")

    # Renaming to same name is allowed
    assert store.rename_group(g1.group_id, "欧美区") is True


def test_return_copy_isolation(tmp_path: Path):
    store = ProfileGroupStore(tmp_path / "groups.json")
    g = store.create_group("原始组")

    # Modifying returned object should not mutate store's internal record
    g.name = "被外部窜改的名字"
    assert store.list_custom_groups()[0].name == "原始组"

    groups = store.list_custom_groups()
    groups.clear()
    assert len(store.list_custom_groups()) == 1


def test_rollback_on_save_failure(tmp_path: Path, monkeypatch):
    store_file = tmp_path / "groups.json"
    store = ProfileGroupStore(store_file)
    store.create_group("初始组")
    assert len(store.list_custom_groups()) == 1

    # Simulate write failure
    from agent import group_manager
    def mock_fail(path, payload):
        raise OSError("Disk write simulated failure")
    monkeypatch.setattr(group_manager, "_atomic_write_json", mock_fail)

    with pytest.raises(OSError, match="Disk write simulated failure"):
        store.create_group("失败的新组")

    # Verify in-memory state rolled back cleanly
    assert len(store.list_custom_groups()) == 1
    assert store.list_custom_groups()[0].name == "初始组"


def test_corrupt_json_recovery(tmp_path: Path):
    store_file = tmp_path / "groups.json"
    store_file.write_text("{corrupted_json_content...", encoding="utf-8")

    # Should safely handle corruption without crashing
    store = ProfileGroupStore(store_file)
    assert len(store.list_custom_groups()) == 0
    # Can still create new groups and save cleanly
    new_g = store.create_group("修复后新组")
    assert len(store.list_custom_groups()) == 1


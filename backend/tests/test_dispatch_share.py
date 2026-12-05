"""出勤份额门槛的端到端场景：按业务叙述逐步验证受理号、准派、签报、撤回与重放。"""
from __future__ import annotations

import os
from pathlib import Path
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    db = Path(tempfile.mkdtemp()) / "scenario.sqlite3"
    monkeypatch.setenv("WORKBENCH_DB", str(db))
    from app.store import Store
    import app.store as store_module
    import app.services  # noqa: F401  触发注册
    import app.main

    store_module.store = Store()
    monkeypatch.setattr("app.services.base.store", store_module.store)
    monkeypatch.setattr("app.services.dispatch_order.store", store_module.store)
    monkeypatch.setattr("app.services.shift_quota.store", store_module.store)
    with TestClient(app.main.app) as test_client:
        yield test_client


def create(client, team="PATR-0003 松岭巡护队", people="6人", fire="FR-001（松岭东坡火情）", shift_time="2026-09-03 09:00"):
    response = client.post(
        "/api/dispatch_order",
        json={"values": {"关联火情": fire, "调度队伍": team, "调度人数": people, "出发时间": shift_time}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"], body
    return body["entry"]


def act(client, entry, action):
    response = client.post(
        f"/api/dispatch_order/{entry['id']}/actions", json={"action": action}
    )
    assert response.status_code == 200
    return response.json()


def quota(client, team, shift):
    rows = client.get("/api/dispatch_order/quota").json()["items"]
    for row in rows:
        if row["班组"] == team and row["班次"] == shift:
            return row
    raise AssertionError(f"no quota {team} {shift}")


def test_full_share_gate_flow(client):
    # 松岭白班可出勤 10 人
    assert quota(client, "松岭巡护队", "白班")["当班可出勤人数"] == "10人"

    first = create(client, people="6人", fire="FR-001（松岭东坡火情）")
    assert first["受理号"].startswith("SL-")
    assert first["准派确认"] == "未确认"
    assert first["可办动作列表"] == ["出勤份额批准", "撤回份额"]
    # 受理不等于占用
    assert quota(client, "松岭巡护队", "白班")["已占人数"] == "0人"

    # 同一白班另一火点的 5 人申请：6+5=11 > 10，不能准派
    second = create(client, people="5人", fire="FR-004（松岭西坡火情）")
    rejected = act(client, first, "出勤份额批准")
    assert rejected["ok"] and rejected["entry"]["份额状态"] == "已准派"
    assert quota(client, "松岭巡护队", "白班")["已占人数"] == "6人"

    blocked = act(client, second, "出勤份额批准")
    assert not blocked["ok"]
    assert "超出1人" in blocked["message"]
    assert second["受理号"] in blocked["message"]

    # 收到受理号的申请者可以继续查看原申请与可办动作
    reopened = client.get(f"/api/dispatch_order/{second['id']}").json()
    assert reopened["受理号"] == second["受理号"]
    assert reopened["可办动作列表"] == ["出勤份额批准", "撤回份额"]
    assert reopened["份额状态"] == "待批"

    # 出发签报需要准派确认；第一张拿到准派后可签报
    assert not act(client, second, "签报出发")["ok"]
    departed = act(client, first, "签报出发")
    assert departed["ok"] and departed["entry"]["status"] == "出发途中"
    assert departed["entry"]["出发签报号"].startswith("CF-")
    assert departed["entry"]["原火点"] == "FR-001（松岭东坡火情）"

    # 重开发车凭条：两笔各自的受理号、确认/等待状态
    slips = client.get("/api/dispatch_order/slips").json()["items"]
    by_receipt = {row["受理号"]: row for row in slips}
    assert by_receipt[first["受理号"]]["出发签报号"] == departed["entry"]["出发签报号"]
    assert by_receipt[second["受理号"]]["准派确认"] == "未确认"


def test_withdraw_releases_once_and_replay_returns_same(client):
    first = create(client, people="6人")
    approved = act(client, first, "出勤份额批准")
    assert approved["ok"]
    assert quota(client, "松岭巡护队", "白班")["已占人数"] == "6人"
    assert quota(client, "松岭巡护队", "白班")["可用人数"] == "4人"

    withdrawn = act(client, first, "撤回份额")
    assert withdrawn["ok"]
    assert withdrawn["entry"]["撤回回执"].startswith("WD-")
    assert quota(client, "松岭巡护队", "白班")["已占人数"] == "0人"
    assert quota(client, "松岭巡护队", "白班")["可用人数"] == "10人"

    replay = act(client, first, "撤回份额")
    assert replay["ok"]
    assert replay["entry"]["撤回回执"] == withdrawn["entry"]["撤回回执"]
    assert "释放出勤份额 6 人" in replay["message"]
    # 只释放一次，重放不会把可用人数推过 10
    assert quota(client, "松岭巡护队", "白班")["可用人数"] == "10人"

    # 撤回后回执可查回同一结果，且原申请仍在
    receipt = client.get(f"/api/dispatch_order/receipts/{withdrawn['entry']['撤回回执']}").json()
    assert receipt["kind"] == "撤回"
    assert receipt["message"] == replay["message"]
    assert receipt["entry"]["受理号"] == first["受理号"]


def test_share_sum_never_exceeds_capacity(client):
    a = create(client, people="6人", fire="FR-001（松岭东坡火情）")
    b = create(client, people="5人", fire="FR-004（松岭西坡火情）")
    assert a["受理号"] != b["受理号"]

    ra = act(client, a, "出勤份额批准")
    rb = act(client, b, "出勤份额批准")
    assert ra["ok"]
    assert not rb["ok"]
    assert "10人" in rb["message"] and "11人" in rb["message"]
    assert quota(client, "松岭巡护队", "白班")["已占人数"] == "6人"

    # 同一时段合计不超 10：再补一张 4 人应能准派
    c = create(client, people="4人", fire="FR-005（松岭北坡火情）")
    rc = act(client, c, "出勤份额批准")
    assert rc["ok"]
    assert quota(client, "松岭巡护队", "白班")["已占人数"] == "10人"
    assert quota(client, "松岭巡护队", "白班")["可用人数"] == "0人"

    # 不同班次不共享份额池
    d = create(client, people="6人", fire="FR-006（松岭南坡火情）", shift_time="2026-09-03 20:00")
    rd = act(client, d, "出勤份额批准")
    assert rd["ok"]
    assert d["班次"] == "夜班"
    assert quota(client, "松岭巡护队", "夜班")["已占人数"] == "6人"


def test_receipt_lookup_returns_original_application_and_actions(client):
    a = create(client, people="6人")
    approved = act(client, a, "出勤份额批准")
    qp = approved["entry"]["准派回执"]
    found = client.get(f"/api/dispatch_order/receipts/{qp}").json()
    assert found["kind"] == "准派"
    assert found["entry"]["id"] == a["id"]
    assert found["entry"]["受理号"] == a["受理号"]
    assert found["entry"]["可办动作列表"] == ["签报出发", "撤回份额"]
    assert found["message"] == approved["message"]

    # 受理号本身查回的仍是最初的受理答复
    sl = client.get(f"/api/dispatch_order/receipts/{a['受理号']}").json()
    assert sl["kind"] == "受理"
    assert "已受理" in sl["message"]


def test_withdraw_approved_share_before_departure_then_replay(client):
    """题目场景：6 人尚未出发时撤回已确认的这笔份额并重放，可用人数只恢复一次。"""
    a = create(client, people="6人")
    act(client, a, "出勤份额批准")
    first_withdraw = act(client, a, "撤回份额")
    replay = act(client, a, "撤回份额")

    rows = client.get("/api/dispatch_order/quota").json()["items"]
    hit = [r for r in rows if r["班组"] == "松岭巡护队" and r["班次"] == "白班"][0]
    assert hit["已占人数"] == "0人"
    assert hit["可用人数"] == "10人"
    assert replay["entry"]["撤回回执"] == first_withdraw["entry"]["撤回回执"]
    assert replay["entry"]["份额状态"] == "已释放"


def test_departed_share_cannot_be_withdrawn(client):
    a = create(client, people="6人")
    act(client, a, "出勤份额批准")
    act(client, a, "签报出发")
    blocked = act(client, a, "撤回份额")
    assert not blocked["ok"]
    assert "已签报出发" in blocked["message"]

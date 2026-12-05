"""扑救调度专用接口：回执查询、出勤份额池与出发凭条。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.services import service_for
from app.store import store

router = APIRouter(prefix="/api/dispatch_order", tags=["扑救调度份额"])


def _dispatch():
    service = service_for("dispatch_order")
    assert service is not None
    return service


@router.get("/receipts/{receipt_no}")
def get_receipt(receipt_no: str) -> dict:
    """按受理号/准派回执/出发签报号/撤回回执查回同一条申请与同一份答复。"""
    found = _dispatch().find_receipt(receipt_no)
    if found is None:
        raise HTTPException(
            status_code=404, detail=f"回执 {receipt_no} 不存在，无法查回原申请"
        )
    return found


@router.get("/quota")
def quota_pool() -> dict:
    """班组班次出勤份额池：当班可出勤、已占、可用人数。"""
    return {"items": _dispatch().quota_snapshot()}


@router.get("/slips")
def departure_slips() -> dict:
    """出发凭条：每笔申请的受理号、准派确认和出发签报状态，可反复打开核对。"""
    service = _dispatch()
    return {"items": [service._decorate(row) for row in store.rows("dispatch_order")]}

"""班组出勤份额领域服务：登记“某班组某班次当班可出勤人数”这一审核门槛。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ShiftQuotaService(BaseModuleService):
    MODULE = "shift_quota"
    ENTITY = "出勤份额"
    OPERATION_TERM = "登记份额"
    ACTION_HOLD = None
    LIST_FIELDS = ["班组", "班次", "值班日期", "可出勤人数", "备注说明"]
    REQUIRED_FIELDS = ["班组", "班次", "可出勤人数"]
    STATUS_ORDER = ["可出勤", "已满员", "已停用"]
    ACTION_RULES = {"开放份额": "可出勤", "满员锁定": "已满员", "停止出勤": "已停用"}
    NEGATIVE_ACTIONS = []

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(**kwargs)
        return [self._with_usage(row) for row in items], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        return self._with_usage(entry) if entry else None

    @staticmethod
    def _with_usage(entry: dict[str, Any]) -> dict[str, Any]:
        from app.services.dispatch_order import (
            _normalize_shift,
            parse_headcount,
            team_key,
        )

        out = dict(entry)
        capacity = parse_headcount(entry.get("可出勤人数"))
        occupied = 0
        for row in store.rows("dispatch_order"):
            if row.get("份额状态") != "已准派":
                continue
            if (
                team_key(str(row.get("班组") or row.get("调度队伍") or ""))
                == team_key(str(entry.get("班组", "")))
                and _normalize_shift(str(row.get("班次", ""))) == _normalize_shift(
                    str(entry.get("班次", ""))
                )
            ):
                occupied += parse_headcount(row.get("调度人数"))
        out["已占人数"] = f"{occupied}人"
        out["可用人数"] = f"{max(capacity - occupied, 0)}人"
        return out

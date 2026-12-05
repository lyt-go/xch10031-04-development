"""扑救调度领域服务。

调度指令在登记时先拿到受理号，受理本身不占用出勤份额；指挥席随后按
「班组 + 班次」核对当班可出勤人数，只有拿到出勤份额批准（准派）后才占用
人数，也才允许签报出发。撤回只释放一次占用，重复撤回返回同一份回执。
"""
from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

REGIONS = ("松岭", "北山", "河滩")
SHIFT_LABELS = ("白班", "夜班")


def parse_headcount(value: Any) -> int:
    """把“6人”“6”“6 人”统一解析成正整数。"""
    match = re.search(r"\d+", str(value or ""))
    return int(match.group()) if match else 0


def _normalize_shift(value: str | None, departure_time: str | None = None) -> str:
    raw = str(value or "").strip()
    if raw:
        if "白" in raw:
            return "白班"
        if "夜" in raw or "晚" in raw:
            return "夜班"
        match = re.search(r"(\d{1,2}):", raw)
        if match:
            return "白班" if 6 <= int(match.group(1)) < 14 else "夜班"
    match = re.search(r"(\d{1,2}):(\d{2})", str(departure_time or ""))
    if not match:
        return "白班"
    hour = int(match.group(1))
    return "白班" if 6 <= hour < 14 else "夜班"


def _date_text(value: str | None) -> str:
    match = re.search(r"(\d{4}-\d{2}-\d{2})", str(value or ""))
    return match.group(1) if match else date.today().isoformat()


def _team_code(value: str) -> str | None:
    match = re.search(r"PATR[-\s]?(\d{3,4})", str(value or ""), re.IGNORECASE)
    return f"PATR-{match.group(1)}" if match else None


def _region(value: str) -> str | None:
    for region in REGIONS:
        if region in str(value or ""):
            return region
    return None


def team_key(value: str) -> str:
    """把“PATR-0003”“PATR-0003 松岭巡护队”“松岭巡护队”归一为同一班组。

    优先使用队伍档案里的所属林区；这样即使申请只写了队伍编号，也能和
    写全称的申请落在同一个出勤份额池里。
    """
    raw = str(value or "").strip()
    code = _team_code(raw)
    if code:
        for team in store.rows("patrol_team"):
            if str(team.get("队伍编号", "")).upper() == code:
                region = _region(str(team.get("所属林区", "")))
                if region:
                    return f"region:{region}"
        return f"code:{code}"
    region = _region(raw)
    if region:
        return f"region:{region}"
    compact = re.sub(r"\s+", "", raw)
    return "name:" + compact


def _team_label(value: str) -> str:
    raw = str(value or "").strip()
    code = _team_code(raw)
    if code:  # 优先显示队伍档案中的全称
        for team in store.rows("patrol_team"):
            if str(team.get("队伍编号", "")).upper() == code:
                return f"{code} {team.get('所属林区', '')}"
    return raw or "未识别班组"


def _shift_key(entry: dict[str, Any]) -> tuple[str, str]:
    """同一时段的判定键：班组 + 班次（不因登记日期不同而拆分份额池）。"""
    team = str(entry.get("班组") or entry.get("调度队伍") or "")
    shift = _normalize_shift(
        entry.get("班次") or entry.get("班次时段") or entry.get("时段"),
        entry.get("出发时间"),
    )
    return team_key(team), shift


class DispatchOrderService(BaseModuleService):
    MODULE = "dispatch_order"
    ENTITY = "调度指令"
    OPERATION_TERM = "下达指令"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "关联火情", "调度队伍", "调度人数", "班组", "班次", "受理号",
        "份额状态", "准派确认", "出发签报号", "可办动作", "出发时间",
        "到达时间", "指挥长", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联火情", "调度队伍", "调度人数"]
    STATUS_ORDER = ["待调度", "已调度", "出发途中", "已到达", "已撤回"]
    # 动作别名最终都落到同一套处理分支，便于旧入口和新叫法同时使用。
    ACTION_RULES = {
        "出勤份额批准": "已调度",
        "准派确认": "已调度",
        "准派份额": "已调度",
        "批准出勤": "已调度",
        "下达指令": "已调度",
        "签报出发": "出发途中",
        "出发确认": "出发途中",
        "确认出发": "出发途中",
        "确认到达": "已到达",
        "撤回份额": "已撤回",
        "撤回队伍": "已撤回",
        "撤回": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回份额", "撤回队伍", "撤回"]

    ACTIONS = {
        "出勤份额批准": "approve",
        "准派确认": "approve",
        "准派份额": "approve",
        "批准出勤": "approve",
        "下达指令": "approve",
        "签报出发": "depart",
        "出发确认": "depart",
        "确认出发": "depart",
        "确认到达": "arrive",
        "撤回份额": "withdraw",
        "撤回队伍": "withdraw",
        "撤回": "withdraw",
    }

    # ------------------------------------------------------------------ helpers
    def _shift(self, entry: dict[str, Any]) -> str:
        return _normalize_shift(
            entry.get("班次") or entry.get("班次时段") or entry.get("时段"),
            entry.get("出发时间"),
        )

    def _team(self, entry: dict[str, Any]) -> str:
        return team_key(str(entry.get("班组") or entry.get("调度队伍") or ""))

    def _quota(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        key, shift = _shift_key(entry)
        matches = [
            row for row in store.rows("shift_quota")
            if team_key(str(row.get("班组", ""))) == key
            and _normalize_shift(str(row.get("班次", ""))) == shift
        ]
        if not matches:
            return None
        dated = _date_text(entry.get("出发时间"))
        same_day = [row for row in matches if _date_text(row.get("值班日期")) == dated]
        return (same_day or matches)[0]

    def _capacity(self, entry: dict[str, Any]) -> int:
        quota = self._quota(entry)
        if quota:
            return parse_headcount(quota.get("可出勤人数"))
        return 0

    def _occupied(self, entry: dict[str, Any]) -> int:
        """同一班组同一班次当前已获准派且未释放的人数。"""
        key, shift = _shift_key(entry)
        total = 0
        for row in store.rows(self.MODULE):
            if row.get("份额状态") != "已准派":
                continue
            if _shift_key(row) == (key, shift):
                total += parse_headcount(row.get("调度人数"))
        return total

    def _next_number(self, rows: list[dict[str, Any]], prefix: str) -> str:
        stamp = datetime.now().strftime("%Y%m%d")
        used = {
            str(row.get(field, ""))
            for row in rows
            for field in ("受理号", "准派回执", "出发签报号", "撤回回执")
        }
        serial = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        candidate = f"{prefix}-{stamp}-{serial:04d}"
        while candidate in used:
            serial += 1
            candidate = f"{prefix}-{stamp}-{serial:04d}"
        return candidate

    def _actions_for(self, entry: dict[str, Any]) -> list[str]:
        status = entry.get("status")
        share = entry.get("份额状态")
        if status == "待调度" and share != "已准派":
            return ["出勤份额批准", "撤回份额"]
        if status == "已调度" and share == "已准派":
            return ["签报出发", "撤回份额"]
        if status == "出发途中":
            return ["确认到达"]
        return []

    def _decorate(self, entry: dict[str, Any]) -> dict[str, Any]:
        """返回带可办动作、可用人数等现场信息的副本，不改变持久记录。"""
        out = dict(entry)
        actions = self._actions_for(entry)
        out["可办动作列表"] = actions
        out["可办动作"] = "、".join(actions) if actions else "无"
        share = entry.get("份额状态") or "待批"
        out["份额状态"] = share
        out["准派确认"] = entry.get("准派确认") or ("已确认" if share == "已准派" else "未确认")
        out["原火点"] = entry.get("关联火情")
        out["调度指令编号"] = f"#{entry.get('id')}"
        capacity = self._capacity(entry)
        occupied = self._occupied(entry)
        amount = parse_headcount(entry.get("调度人数"))
        out["班组"] = entry.get("班组") or _team_label(str(entry.get("调度队伍", "")))
        out["班次"] = entry.get("班次") or self._shift(entry)
        out["当班可出勤人数"] = f"{capacity}人"
        out["已占人数"] = f"{occupied}人"
        out["可用人数"] = f"{max(capacity - occupied, 0)}人"
        out["本次申请人数"] = f"{amount}人"
        return out

    def _message(self, entry: dict[str, Any], text: str) -> str:
        receipt = entry.get("受理号") or ""
        return f"{text}（受理号 {receipt}）" if receipt else text

    # -------------------------------------------------------------------- CRUD
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        if parse_headcount(values.get("调度人数")) <= 0:
            return None, ["调度人数须为正整数"]

        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False

        entry["班组"] = str(values.get("班组") or "").strip() or _team_label(
            str(entry.get("调度队伍", ""))
        )
        entry["班次"] = _normalize_shift(
            values.get("班次") or values.get("班次时段"),
            str(entry.get("出发时间") or ""),
        )
        entry["受理号"] = self._next_number(rows, "SL")
        entry["份额状态"] = "待批"
        entry["准派确认"] = "未确认"
        entry["出发签报号"] = ""
        entry["撤回回执"] = ""
        entry["占用人数"] = "0人"
        entry["受理结果"] = (
            f"调度指令 #{entry['id']} 已受理，受理号 {entry['受理号']}；"
            f"{entry['班组']}{entry['班次']}本次申请 {entry['调度人数']}，尚未形成占用"
        )
        entry["可办动作"] = "出勤份额批准、撤回份额"
        rows.append(entry)
        return entry, []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        return (self._decorate(entry) if entry else None), missing

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        return (self._decorate(entry) if entry else None), message

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(**kwargs)
        return [self._decorate(row) for row in items], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        return self._decorate(entry) if entry else None

    # ----------------------------------------------------------------- actions
    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        branch = self.ACTIONS.get(action)
        if branch is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if branch == "approve":
            return self._approve(entry)
        if branch == "depart":
            return self._depart(entry)
        if branch == "arrive":
            return self._arrive(entry)
        return self._withdraw(entry)

    def _approve(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("份额状态") == "已准派":
            return None, self._message(
                entry,
                f"该申请已获出勤份额批准（准派回执 {entry.get('准派回执')}），不能重复批准",
            )
        if entry.get("status") == "已撤回" or entry.get("份额状态") == "已释放":
            return None, self._message(entry, "申请已撤回，出勤份额已释放，不能准派")

        amount = parse_headcount(entry.get("调度人数"))
        capacity = self._capacity(entry)
        occupied = self._occupied(entry)
        if capacity <= 0:
            return None, self._message(
                entry, f"{entry.get('班组')} {self._shift(entry)} 未配置当班可出勤人数，无法准派"
            )
        if occupied + amount > capacity:
            return None, self._message(
                entry,
                f"{_team_label(str(entry.get('调度队伍', '')))}{self._shift(entry)}当班可出勤"
                f"{capacity}人，已占{occupied}人，本次申请{amount}人，"
                f"合计{occupied + amount}人，超出{occupied + amount - capacity}人，不能准派",
            )

        entry["份额状态"] = "已准派"
        entry["准派确认"] = "已确认"
        entry["准派回执"] = self._next_number(store.rows(self.MODULE), "QP")
        entry["准派时间"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry["占用人数"] = f"{amount}人"
        entry["status"] = "已调度"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["可办动作"] = "签报出发、撤回份额"
        entry["准派结果"] = self._message(
            entry,
            f"已获出勤份额批准，准派确认 {entry['准派回执']}；"
            f"{self._shift(entry)}已占 {occupied + amount}/{capacity} 人，可签报出发",
        )
        return entry, entry["准派结果"]

    def _depart(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") in ("出发途中", "已到达"):
            return None, self._message(
                entry, f"已签报出发（出发签报号 {entry.get('出发签报号')}），不能重复签报"
            )
        if entry.get("份额状态") != "已准派" or entry.get("status") == "已撤回":
            return None, self._message(
                entry, "调度指令尚未获得出勤份额批准（准派确认），不能签报出发"
            )

        entry["status"] = "出发途中"
        entry["出发确认"] = "已签报"
        entry["出发签报号"] = self._next_number(store.rows(self.MODULE), "CF")
        entry["实际出发时间"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry["原火点"] = entry.get("关联火情")
        entry["调度指令编号"] = f"#{entry.get('id')}"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["可办动作"] = "确认到达"
        entry["出发结果"] = self._message(
            entry,
            f"已签报出发，出发签报号 {entry['出发签报号']}；"
            f"调度指令 #{entry.get('id')} 的 {entry.get('调度人数')} "
            f"对应原火点 {entry.get('关联火情')}",
        )
        return entry, entry["出发结果"]

    def _arrive(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") != "出发途中":
            return None, self._message(entry, "只有已签报出发的调度指令才能确认到达")
        entry["status"] = "已到达"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["可办动作"] = "无"
        message = self._message(entry, "已确认到达")
        entry["到达结果"] = message
        return entry, message

    def _withdraw(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        # 撤回是幂等的：重发同一撤回动作不会再释放一次份额，而是查回同一结果。
        if entry.get("撤回回执"):
            return entry, entry.get("撤回结果") or self._message(
                entry, f"已撤回（撤回回执 {entry['撤回回执']}）"
            )
        if entry.get("status") == "已到达":
            return None, self._message(entry, "队伍已到达，出勤份额已实际使用，不能撤回")
        if entry.get("status") == "出发途中":
            return None, self._message(
                entry,
                f"已签报出发（出发签报号 {entry.get('出发签报号')}），份额已实际使用，不能撤回",
            )

        released = 0
        if entry.get("份额状态") == "已准派":
            released = parse_headcount(entry.get("调度人数"))
            entry["份额状态"] = "已释放"
            entry["占用人数"] = "0人"
        entry["status"] = "已撤回"
        entry["pending"] = False
        entry["abnormal"] = True
        entry["撤回回执"] = self._next_number(store.rows(self.MODULE), "WD")
        entry["撤回时间"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry["可办动作"] = "无"
        entry["撤回结果"] = self._message(
            entry,
            f"已撤回（撤回回执 {entry['撤回回执']}），释放出勤份额 {released} 人；"
            "重复撤回不会再次释放",
        )
        return entry, entry["撤回结果"]

    # ---------------------------------------------------------------- lookups
    def quota_snapshot(self) -> list[dict[str, Any]]:
        """输出每个班组班次的可出勤、已占和可用人数，供出发凭条展示。"""
        rows = store.rows("shift_quota")
        snapshot: list[dict[str, Any]] = []
        for quota in rows:
            cap = parse_headcount(quota.get("可出勤人数"))
            key = (team_key(str(quota.get("班组", ""))), _normalize_shift(str(quota.get("班次", ""))))
            occupied = sum(
                parse_headcount(row.get("调度人数"))
                for row in store.rows(self.MODULE)
                if row.get("份额状态") == "已准派"
                and _shift_key(row) == key
            )
            snapshot.append(
                {
                    **quota,
                    "班组": quota.get("班组"),
                    "班次": key[1],
                    "当班可出勤人数": f"{cap}人",
                    "已占人数": f"{occupied}人",
                    "可用人数": f"{max(cap - occupied, 0)}人",
                }
            )
        return snapshot

    def find_receipt(self, receipt_no: str) -> dict[str, Any] | None:
        receipt_no = str(receipt_no or "").strip()
        fields = {
            "受理号": "受理",
            "准派回执": "准派",
            "出发签报号": "出发",
            "撤回回执": "撤回",
        }
        for row in store.rows(self.MODULE):
            for field, kind in fields.items():
                if str(row.get(field) or "") == receipt_no:
                    return {
                        "receipt_no": receipt_no,
                        "kind": kind,
                        "ok": True,
                        "message": row.get(f"{kind}结果") or row.get("撤回结果") or "",
                        "entry": self._decorate(row),
                    }
        return None

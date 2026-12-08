"""复测单领域逻辑：荷载试验加载工况对照、补测范围下发与更正版交接。

三条不可越过的约束：

1. 一张复测单只承载对照板上被选中的那一个加载工况。同一试验挂多个
   工况时，未选中的工况（例如左侧均载）不能被顺带安排，也不能进入
   已开出的原单。
2. 发单是幂等的：以（试验、区段、工况编号、工况版本）为键，重试发单
   只会沿用首张单，不会重复下发。
3. 更正版只更正“实际加载”的归属：已经领工的旧单里，不加载的杆件
   定位仍由原接手人负责；需要加载的挠度、残余变形必须按更正后的加载
   位置重新领取。重开旧单不得换工况，维修待办始终列出尚未领取的范围。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

ORDER_MODULE = "retest_order"
CONDITION_MODULE = "load_test_condition"

ORDER_STATUSES = [
    "待领取",
    "已领取",
    "定位已验收",
    "定位已结",
    "待加载",
    "需重领",
    "已补测",
    "已关闭",
]

# 不加载、可由原接手人继续完成的检查。
NON_LOADING_CHECKS = ["杆件定位", "定位记录复核"]
# 必须按加载位置执行、归属实际加载工况的检查。
LOADING_CHECKS = ["实际加载", "挠度复测", "残余变形复测"]

ACTION_ALIASES = {
    "领取": "领取复测单",
    "领工": "领取复测单",
    "接手": "领取复测单",
    "提交实地定位验收": "提交定位验收",
    "实地定位验收": "提交定位验收",
    "定位验收": "提交定位验收",
    "申请加载": "申请实际加载",
    "实际加载": "申请实际加载",
    "定位先结": "先结定位",
    "先结": "先结定位",
    "重领": "按更正工况重领",
    "按更正版重领": "按更正工况重领",
    "重开": "重新打开复测单",
    "重新打开": "重新打开复测单",
    "完成复测": "完成补测",
    "关闭": "关闭复测单",
    "选为补测范围": "纳入补测范围",
    "纳入范围": "纳入补测范围",
}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _test_rows() -> list[dict[str, Any]]:
    return store.rows("load_test")


def _find_test(test_id: Any) -> dict[str, Any] | None:
    tid = _as_int(test_id)
    return next((row for row in _test_rows() if row.get("id") == tid), None)


def _condition_rows() -> list[dict[str, Any]]:
    return store.rows(CONDITION_MODULE)


def _find_condition(condition_ref: Any) -> dict[str, Any] | None:
    if isinstance(condition_ref, dict):
        condition_ref = condition_ref.get("工况编号") or condition_ref.get("id")
    if condition_ref in (None, ""):
        return None
    text = str(condition_ref).strip()
    for row in _condition_rows():
        if str(row.get("id")) == text or str(row.get("工况编号", "")) == text:
            return row
    return None


def _condition_view(cond: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": cond.get("id"),
        "工况编号": cond.get("工况编号"),
        "对应试验": cond.get("对应试验"),
        "试验记录ID": cond.get("试验记录ID"),
        "对应桥梁": cond.get("对应桥梁"),
        "区段": cond.get("区段"),
        "加载工况": cond.get("加载工况"),
        "加载位置": cond.get("加载位置"),
        "工况版本": cond.get("工况版本"),
        "版本序号": cond.get("版本序号"),
        "轮次": cond.get("轮次"),
        "最大挠度": cond.get("最大挠度"),
        "残余变形": cond.get("残余变形"),
        "提出人": cond.get("提出人"),
        "记录日期": cond.get("记录日期"),
        "更正说明": cond.get("更正说明", ""),
        "替代工况": cond.get("替代工况", ""),
        "是否当前": bool(cond.get("是否当前")),
        "状态": cond.get("status"),
    }


def _conditions_of_test(test_id: int) -> list[dict[str, Any]]:
    return [
        row for row in _condition_rows()
        if _as_int(row.get("试验记录ID")) == test_id
    ]


def _latest_condition(test_id: int, load_case: str) -> dict[str, Any] | None:
    """同一试验、同一加载工况下版本序号最大的工况。"""
    matches = [
        row for row in _conditions_of_test(test_id)
        if str(row.get("加载工况", "")) == load_case
    ]
    if not matches:
        return None
    return max(matches, key=lambda row: _as_int(row.get("版本序号"), 0))


def _superseding_condition(cond: dict[str, Any]) -> dict[str, Any] | None:
    """返回替代该工况的更正版工况（同加载工况、版本更新）。"""
    test_id = _as_int(cond.get("试验记录ID"))
    latest = _latest_condition(test_id, str(cond.get("加载工况", "")))
    if latest is None:
        return None
    if _as_int(latest.get("版本序号"), 0) <= _as_int(cond.get("版本序号"), 0):
        return None
    return latest


def _is_superseded(cond: dict[str, Any]) -> bool:
    return _superseding_condition(cond) is not None


# ---------------------------------------------------------------------------
# 对照板
# ---------------------------------------------------------------------------

def board(test_id: Any, span: str | None = None, *,
          selected: str | None = None) -> dict[str, Any]:
    """荷载试验加载工况对照板：把同一试验的工况并列，标出选中项。"""
    test = _find_test(test_id)
    if test is None:
        return {"ok": False, "message": f"荷载试验 {test_id} 不存在，无法打开对照板",
                "test": None, "conditions": [], "orders": []}

    orders = [
        row for row in store.rows(ORDER_MODULE)
        if _as_int(row.get("试验记录ID")) == _as_int(test_id)
    ]
    conditions = _conditions_of_test(_as_int(test_id))
    wanted_span = (span or "").strip()
    if wanted_span:
        conditions = [row for row in conditions if str(row.get("区段", "")) == wanted_span]
    # 对照板上的选中项：已发单则以单上工况为准；未发单时接受预览选择。
    active_orders = [row for row in orders if row.get("状态") != "已关闭"]
    selected_order = next(
        (row for row in active_orders if row.get("是否重领单") is not True),
        active_orders[0] if active_orders else None,
    )
    selected_no = selected_order.get("工况编号") if selected_order else None
    if selected_no is None and selected is not None:
        cond_preview = _find_condition(selected)
        if cond_preview is not None and _as_int(cond_preview.get("试验记录ID")) == _as_int(test_id):
            selected_no = cond_preview.get("工况编号")

    condition_views: list[dict[str, Any]] = []
    for cond in conditions:
        view = _condition_view(cond)
        order = next(
            (row for row in orders if row.get("工况编号") == cond.get("工况编号")),
            None,
        )
        view["是否选中"] = cond.get("工况编号") == selected_no
        view["复测单"] = order.get("单号") if order else None
        view["复测单状态"] = order.get("状态") if order else None
        view["是否更正版"] = bool(cond.get("替代工况"))
        view["被替代"] = _is_superseded(cond)
        view["可发单"] = not view["是否选中"] and order is None
        if order is None and not view["是否选中"] and selected_order is not None:
            view["不可安排原因"] = (
                f"同一试验已选择「{selected_order.get('加载工况')}」"
                f"（{selected_order.get('工况版本')}），本工况未选中，不得进入原办件"
            )
        elif view["是否选中"]:
            view["不可安排原因"] = ""
        else:
            view["不可安排原因"] = ""
        condition_views.append(view)

    spans = sorted(
        {str(row.get("区段")) for row in _conditions_of_test(_as_int(test_id))}
    )
    return {
        "ok": True,
        "message": "对照板已读取",
        "test": {
            "id": test.get("id"),
            "试验编号": test.get("试验编号"),
            "对应桥梁": test.get("对应桥梁"),
            "试验类型": test.get("试验类型"),
            "加载工况": test.get("加载工况"),
            "最大挠度": test.get("最大挠度"),
            "残余变形": test.get("残余变形"),
            "status": test.get("status"),
        },
        "spans": spans,
        "conditions": condition_views,
        "orders": [_order_view(row) for row in orders],
        "selected_condition": (
            _condition_view(_find_condition(selected_no)) if selected_no else None
        ),
        "selected_span": selected_order.get("区段") if selected_order else (wanted_span or None),
        "unselected_conditions": [
            view["加载工况"] for view in condition_views if not view["是否选中"]
        ],
        "rule": "同一试验一次只安排一个复测工况；未选中的工况不得进入原单。",
    }


# ---------------------------------------------------------------------------
# 发单
# ---------------------------------------------------------------------------

def create_order(payload: dict[str, Any]) -> dict[str, Any]:
    """把对照板上选定的区段与工况交给维修编制员，幂等下发复测单。"""
    test_id = _as_int(payload.get("test_id") or payload.get("对应试验ID"))
    condition = _find_condition(payload.get("condition_id") or payload.get("工况编号"))
    submitter = str(payload.get("提交人") or "试验员").strip() or "试验员"
    span = str(payload.get("span") or payload.get("区段") or "").strip()

    test = _find_test(test_id)
    if test is None:
        return {"ok": False, "message": f"荷载试验 {test_id or '(未指定)'} 不存在", "order": None}
    if condition is None:
        return {"ok": False, "message": "请先在对照板选择区段与加载工况", "order": None}
    if _as_int(condition.get("试验记录ID")) != test_id:
        return {"ok": False, "message": "所选工况不属于该荷载试验，无法发单", "order": None}
    if span and str(condition.get("区段", "")) != span:
        return {"ok": False, "message": f"所选工况属于「{condition.get('区段')}」，与选定区段「{span}」不一致，无法发单",
                "order": None}
    # 选到旧版工况也允许发单：旧单会明确标注“已被更正”，
    # 用于承载不加载的定位与交接，而实际加载必须按更正版重领。
    corrected = _is_superseded(condition)

    with store.edit(ORDER_MODULE):
        rows = store.rows(ORDER_MODULE)

        # 幂等：同一试验、区段、工况编号、工况版本只允许一张单。
        existing = next(
            (row for row in rows
             if _as_int(row.get("试验记录ID")) == test_id
             and str(row.get("区段")) == str(condition.get("区段"))
             and str(row.get("工况编号")) == str(condition.get("工况编号"))
             and str(row.get("工况版本")) == str(condition.get("工况版本"))
             and row.get("是否重领单") is not True),
            None,
        )
        if existing is not None:
            return {
                "ok": True,
                "duplicate": True,
                "message": f"复测单 {existing.get('单号')} 已存在，重试未重复发单",
                "order": _order_view(existing),
            }

        # 同一试验只能有一个被选中的复测工况。
        other_active = next(
            (row for row in rows
             if _as_int(row.get("试验记录ID")) == test_id
             and row.get("状态") != "已关闭"
             and row.get("是否重领单") is not True
             and str(row.get("工况编号")) != str(condition.get("工况编号"))),
            None,
        )
        if other_active is not None:
            return {
                "ok": False,
                "message": (
                    f"同一试验已选择「{other_active.get('加载工况')}」"
                    f"（{other_active.get('工况版本')}，单号 {other_active.get('单号')}）；"
                    f"「{condition.get('加载工况')}」未选中，不得安排"
                ),
                "order": _order_view(other_active),
            }

        order = _new_order(rows, test, condition, submitter)
        rows.append(order)
        return {"ok": True, "duplicate": False,
                "message": f"复测单 {order.get('单号')} 已下发维修待办", "order": _order_view(order)}


def _new_order(rows: list[dict[str, Any]], test: dict[str, Any],
               condition: dict[str, Any], submitter: str,
               *, rework_of: dict[str, Any] | None = None,
               scope: list[str] | None = None) -> dict[str, Any]:
    oid = _next_id(rows)
    seq = len([row for row in rows if row.get("是否重领单") is not True]) + 1
    number = f"RETS-{seq:03d}"
    while any(row.get("单号") == number for row in rows):
        seq += 1
        number = f"RETS-{seq:03d}"
    return {
        "id": oid,
        "status": "待领取",
        "单号": number,
        "对应试验": test.get("试验编号"),
        "试验记录ID": test.get("id"),
        "对应桥梁": test.get("对应桥梁"),
        "区段": condition.get("区段"),
        "加载工况": condition.get("加载工况"),
        "加载位置": condition.get("加载位置"),
        "工况编号": condition.get("工况编号"),
        "工况版本": condition.get("工况版本"),
        "提出轮次": condition.get("轮次"),
        "最大挠度": condition.get("最大挠度"),
        "残余变形": condition.get("残余变形"),
        "状态": "待领取",
        "提交人": submitter,
        "接收人": "",
        "提交时间": _now(),
        "领工时间": "",
        "定位验收时间": "",
        "加载申请时间": "",
        "定位结论": "",
        "加载安排": "",
        "重领单号": "",
        "原单号": rework_of.get("单号") if rework_of else "",
        "是否重领单": bool(rework_of),
        "重领检查": scope or [],
        "关联方案": "",
        "纳入范围": False,
        "关闭原因": "",
        "重开时间": "",
        "备注说明": "",
    }


# ---------------------------------------------------------------------------
# 复测单视图
# ---------------------------------------------------------------------------

def _scope_of(order: dict[str, Any], superseded_by: dict[str, Any] | None) -> list[str]:
    if order.get("是否重领单"):
        return list(order.get("重领检查") or LOADING_CHECKS)
    if superseded_by is not None:
        return list(LOADING_CHECKS)
    return list(NON_LOADING_CHECKS + LOADING_CHECKS)


def _action_set(order: dict[str, Any], superseded_by: dict[str, Any] | None) -> list[str]:
    status = order.get("状态")
    if status == "待领取":
        return ["领取复测单", "纳入补测范围", "关闭复测单"]
    if status == "已领取":
        return ["提交定位验收", "重新打开复测单", "关闭复测单"]
    if status == "定位已验收":
        actions = ["先结定位"] if superseded_by else []
        actions += ["申请实际加载", "重新打开复测单", "关闭复测单"]
        return actions
    if status == "定位已结":
        actions = []
        if superseded_by and not order.get("重领单号"):
            actions.append("按更正工况重领")
        actions += ["重新打开复测单", "关闭复测单"]
        return actions
    if status == "需重领":
        return ["按更正工况重领", "重新打开复测单", "关闭复测单"]
    if status == "待加载":
        return ["完成补测", "关闭复测单"]
    if status == "已补测":
        return ["关闭复测单", "重新打开复测单"]
    if status == "已关闭":
        return ["重新打开复测单"]
    return []


def list_conditions(*, test_id: Any = None, span: str | None = None,
                    load_case: str | None = None) -> list[dict[str, Any]]:
    rows = _condition_rows()
    if test_id not in (None, "", 0):
        rows = [row for row in rows if _as_int(row.get("试验记录ID")) == _as_int(test_id)]
    if span:
        rows = [row for row in rows if str(row.get("区段")) == span]
    if load_case:
        rows = [row for row in rows if str(row.get("加载工况")) == load_case]
    return [_condition_view(row) for row in rows]


def _order_view(order: dict[str, Any]) -> dict[str, Any]:
    cond = _find_condition(order.get("工况编号"))
    superseded_by = _superseding_condition(cond) if cond else None
    view = dict(order)
    view["工况"] = _condition_view(cond) if cond else None
    view["更正后工况"] = _condition_view(superseded_by) if superseded_by else None
    view["已更正"] = superseded_by is not None
    view["可执行动作"] = _action_set(order, superseded_by)
    view["承接范围"] = _scope_of(order, superseded_by)
    view["未领取范围"] = _unclaimed_scope(order, superseded_by)

    if superseded_by is not None:
        view["仍由接手人负责"] = list(NON_LOADING_CHECKS)
        view["需按更正工况重领"] = list(LOADING_CHECKS)
        view["下一次加载归属"] = (
            f"{superseded_by.get('工况编号')}（{superseded_by.get('工况版本')}）"
            f"{superseded_by.get('加载位置')}"
        )
        view["交接说明"] = (
            f"原单 {order.get('单号')} 的杆件定位由接手人"
            f"「{order.get('接收人') or '待领取'}」继续负责；"
            f"实际加载、挠度与残余变形须按更正版 "
            f"{superseded_by.get('工况编号')}（{superseded_by.get('工况版本')}，"
            f"{superseded_by.get('加载位置')}）重新领取。"
        )
        view["冲突提示"] = (
            f"原现场记录加载位置为「{cond.get('加载位置')}」，"
            f"更正版确认位置为「{superseded_by.get('加载位置')}」，实际加载前须重新核对。"
        )
        if order.get("定位结论"):
            view["原定位可先结"] = True
        else:
            view["原定位可先结"] = bool(order.get("定位验收时间"))
    else:
        view["仍由接手人负责"] = []
        view["需按更正工况重领"] = []
        view["下一次加载归属"] = (
            f"{cond.get('工况编号')}（{cond.get('工况版本')}）{cond.get('加载位置')}"
            if cond else ""
        )
        view["交接说明"] = ""
        view["冲突提示"] = ""
        view["原定位可先结"] = False

    # 提出依据：以哪一轮挠度、残余变形提出，以及同试验未选中的工况。
    lineage = []
    if cond:
        for row in _conditions_of_test(_as_int(cond.get("试验记录ID"))):
            if str(row.get("加载工况")) != str(cond.get("加载工况")):
                continue
            lineage.append({
                "工况编号": row.get("工况编号"),
                "工况版本": row.get("工况版本"),
                "轮次": row.get("轮次"),
                "加载位置": row.get("加载位置"),
                "最大挠度": row.get("最大挠度"),
                "残余变形": row.get("残余变形"),
                "是否当前": bool(row.get("是否当前")),
                "更正说明": row.get("更正说明", ""),
            })
    siblings = [
        _condition_view(row)
        for row in (_conditions_of_test(_as_int(cond.get("试验记录ID"))) if cond else [])
        if cond and str(row.get("加载工况")) != str(cond.get("加载工况"))
    ]
    view["提出依据"] = {
        "工况沿革": lineage,
        "本单提出轮次": order.get("提出轮次"),
        "本单最大挠度": order.get("最大挠度"),
        "本单残余变形": order.get("残余变形"),
        "同试验未选中工况": [
            {"加载工况": row.get("加载工况"), "工况编号": row.get("工况编号"),
             "轮次": row.get("轮次"), "最大挠度": row.get("最大挠度"),
             "残余变形": row.get("残余变形")}
            for row in siblings
        ],
        "说明": "挠度与残余变形取自本单所载工况的提出轮次，不随未选中工况合并。",
    }
    return view


def _unclaimed_scope(order: dict[str, Any], superseded_by: dict[str, Any] | None) -> list[str]:
    status = order.get("状态")
    if status == "已关闭":
        return []
    if status == "待领取":
        return _scope_of(order, superseded_by)
    if status == "已领取":
        if superseded_by:
            return list(NON_LOADING_CHECKS + LOADING_CHECKS)
        return list(NON_LOADING_CHECKS + LOADING_CHECKS)
    if status == "定位已验收":
        return list(LOADING_CHECKS)
    if status in ("定位已结", "需重领"):
        if order.get("重领单号"):
            return []
        return list(LOADING_CHECKS)
    if status == "待加载":
        return ["实际加载（已申请，待执行）"]
    return []


def get_order(order_id: Any) -> dict[str, Any] | None:
    order = next((row for row in store.rows(ORDER_MODULE) if row.get("id") == _as_int(order_id)), None)
    return _order_view(order) if order else None


def list_orders(*, test_id: Any = None, bridge: str | None = None,
                status: str | None = None, include_closed: bool = True) -> list[dict[str, Any]]:
    rows = store.rows(ORDER_MODULE)
    if test_id not in (None, "", 0):
        rows = [row for row in rows if _as_int(row.get("试验记录ID")) == _as_int(test_id)]
    if bridge:
        rows = [row for row in rows if str(row.get("对应桥梁")) == bridge]
    if status:
        rows = [row for row in rows if str(row.get("状态")) == status]
    if not include_closed:
        rows = [row for row in rows if row.get("状态") != "已关闭"]
    return [_order_view(row) for row in rows]


def repair_todo(*, test_id: Any = None, bridge: str | None = None, plan_no: str | None = None,
                include_closed: bool = False) -> dict[str, Any]:
    """维修待办：列出所有尚未领取的补测范围，含更正版待重领部分。"""
    orders = list_orders(test_id=test_id, bridge=bridge, include_closed=include_closed)
    if plan_no:
        orders = [
            order for order in orders
            if order.get("关联方案") in (plan_no, "") or order.get("纳入范围")
        ]
    pending = [order for order in orders if order.get("未领取范围")]
    claimed = [order for order in orders if not order.get("未领取范围")]
    return {
        "ok": True,
        "orders": pending,
        "claimed": claimed,
        "pending_count": len(pending),
        "total": len(orders),
        "message": (
            f"维修待办尚有 {len(pending)} 项未领取范围"
            if pending else "维修待办暂无未领取范围"
        ),
    }


# ---------------------------------------------------------------------------
# 动作
# ---------------------------------------------------------------------------

def _resolve_action(action: str) -> str:
    text = (action or "").strip()
    return ACTION_ALIASES.get(text, text)


def _normalize_owner(value: Any) -> str:
    return str(value or "").strip()


def order_action(order_id: Any, action: str, payload: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
    payload = payload or {}
    resolved = _resolve_action(action)
    receiver = _normalize_owner(
        payload.get("接收人") or payload.get("receiver") or payload.get("领取人")
    )
    plan_no = str(payload.get("方案编号") or payload.get("plan_no") or "").strip()
    remark = str(payload.get("备注说明") or payload.get("remark") or "").strip()

    with store.edit(ORDER_MODULE):
        rows = store.rows(ORDER_MODULE)
        order = next((row for row in rows if row.get("id") == _as_int(order_id)), None)
        if order is None:
            return None, f"复测单 {order_id} 不存在或已归档"
        cond = _find_condition(order.get("工况编号"))
        superseded_by = _superseding_condition(cond) if cond else None
        status = order.get("状态")

        if resolved == "领取复测单":
            if status != "待领取":
                return _order_view(order), f"复测单 {order.get('单号')} 当前为{status}，不能重复领取"
            if not receiver:
                receiver = "维修编制员"
            order["接收人"] = receiver
            order["status"] = "已领取"
            order["状态"] = "已领取"
            order["领工时间"] = _now()
            return _order_view(order), (
                f"复测单 {order.get('单号')} 已由「{receiver}」领工，"
                f"工况锁定为 {order.get('加载工况')} {order.get('工况版本')}"
            )

        if resolved == "重新打开复测单":
            if status == "待领取":
                return _order_view(order), "复测单尚未领取，无需重开"
            if status == "已关闭":
                order["status"] = "已领取" if order.get("领工时间") else "待领取"
                order["状态"] = order["status"]
                order["关闭原因"] = ""
            elif status in ("已补测",):
                order["status"] = "待加载"
                order["状态"] = "待加载"
            # 已领取 / 定位已验收 / 定位已结 / 需重领：保持工况，仅记录重开。
            order["重开时间"] = _now()
            if remark:
                order["备注说明"] = remark
            # 重开不等于重置进度：未完成的范围按当前状态重新暴露给维修待办。
            # 已重领出去的范围仍由对应的重领单承接，不在原单上重复生成。
            if status in ("定位已结", "需重领") and superseded_by is not None:
                order["加载安排"] = (
                    f"重开后实际加载仍未领取，须按 {_format_condition(superseded_by)} 重领"
                    if not order.get("重领单号")
                    else f"实际加载仍由重领单 {order.get('重领单号')} 承接"
                )
            condition_line = f"{order.get('加载工况')} {order.get('工况版本')}（{order.get('工况编号')}）"
            warning = ""
            if superseded_by is not None:
                warning = (
                    f"；本单已被 {superseded_by.get('工况编号')}（{superseded_by.get('工况版本')}）更正，"
                    f"重开后仍不得改选其它工况，实际加载须按更正版重领"
                )
            scope_line = "、".join(_unclaimed_scope(order, superseded_by)) or "无"
            handover_line = ""
            if order.get("重领单号"):
                handover_line = f"；未领取的实际加载仍由重领单 {order.get('重领单号')} 承接，本单不重复派单"
                scope_line = "无（已交接）"
            return _order_view(order), (
                f"复测单 {order.get('单号')} 已重新打开，工况仍为 {condition_line}，"
                f"未领取范围 {scope_line}{handover_line}{warning}"
            )

        if resolved == "提交定位验收":
            if status not in ("已领取", "定位已验收"):
                return _order_view(order), f"复测单当前为{status}，需先领取并由接手人提交定位验收"
            if not order.get("接收人") and not receiver:
                return _order_view(order), "缺少接手人，请先领取复测单"
            if receiver:
                order["接收人"] = receiver
            order["定位验收时间"] = _now()
            order["status"] = "定位已验收"
            order["状态"] = "定位已验收"
            if superseded_by is not None:
                order["定位结论"] = (
                    "杆件定位验收通过（不加载）；实际加载须按更正后工况重领"
                )
                order["加载安排"] = f"下次实际加载归属 {_format_condition(superseded_by)}"
                message = (
                    f"{order.get('单号')} 原偏载实地定位验收已提交；"
                    f"原定位可先结，下一次实际加载归属 "
                    f"{superseded_by.get('工况编号')}（{superseded_by.get('工况版本')}）"
                    f"{superseded_by.get('加载位置')}。现场记录位置「"
                    f"{cond.get('加载位置') if cond else ''}」与更正版不一致，加载前须重新核对。"
                )
            else:
                order["定位结论"] = "杆件定位验收通过"
                order["加载安排"] = "可按本工况申请实际加载"
                message = f"{order.get('单号')} 杆件定位验收已提交，可申请实际加载"
            return _order_view(order), message

        if resolved == "申请实际加载":
            if status not in ("定位已验收",):
                return _order_view(order), (
                    f"复测单当前为{status}，须先提交实地定位验收再申请实际加载"
                )
            if superseded_by is not None:
                # 实际加载不属于旧工况：只核对归属，不改变原单状态。
                order["加载安排"] = (
                    f"实际加载不归属 {order.get('工况编号')}（{order.get('工况版本')}），"
                    f"归属 {_format_condition(superseded_by)}；原定位可先结。"
                )
                return _order_view(order), (
                    f"实际加载未受理：{order.get('单号')} 的加载位置已被更正为"
                    f"{superseded_by.get('加载位置')}。原定位可先结，"
                    f"下一次真正加载归属 {superseded_by.get('工况编号')}"
                    f"（{superseded_by.get('工况版本')}），请先结定位后按更正工况重领。"
                )
            order["加载申请时间"] = _now()
            order["status"] = "待加载"
            order["状态"] = "待加载"
            order["加载安排"] = f"按 {_format_condition(cond) if cond else order.get('加载位置')} 执行实际加载"
            return _order_view(order), f"{order.get('单号')} 已受理实际加载申请，等待现场执行"

        if resolved == "先结定位":
            if status != "定位已验收":
                return _order_view(order), f"复测单当前为{status}，须先提交实地定位验收"
            if superseded_by is None:
                return _order_view(order), "本工况未被更正，定位随实际加载一并完成，无需先结"
            order["定位结论"] = (
                "原定位可先结：杆件定位与定位记录复核已完成，不加载部分由原接手人负责"
            )
            order["status"] = "定位已结"
            order["状态"] = "定位已结"
            order["加载安排"] = (
                f"剩余实际加载、挠度与残余变形按 {_format_condition(superseded_by)} 重领"
            )
            return _order_view(order), (
                f"{order.get('单号')} 原偏载定位已先结，仍由接手人"
                f"「{order.get('接收人') or '原接手人'}」负责；"
                f"下一次实际加载归属 {superseded_by.get('工况编号')}"
                f"（{superseded_by.get('工况版本')}），需按更正工况重领"
            )

        if resolved == "按更正工况重领":
            if superseded_by is None:
                return _order_view(order), "本工况没有更正版，不能按更正工况重领"
            if status not in ("定位已结", "需重领", "定位已验收"):
                return _order_view(order), f"复测单当前为{status}，须先提交定位验收并结清原定位"
            if order.get("重领单号"):
                existing = next(
                    (row for row in rows if row.get("单号") == order.get("重领单号")), None
                )
                return (_order_view(existing) if existing else _order_view(order),
                        f"复测单 {order.get('单号')} 已重领至 {order.get('重领单号')}，重试未重复发单")
            # 重领只承接更正版的实际加载，绝不带入未选中工况。
            rework = _new_order(rows, _find_test(_as_int(order.get("试验记录ID"))) or {},
                                superseded_by, order.get("提交人") or "试验员",
                                rework_of=order, scope=list(LOADING_CHECKS))
            rework["加载位置"] = superseded_by.get("加载位置")
            rework["备注说明"] = (
                f"由 {order.get('单号')} 按更正版重领；不含未选中工况"
            )
            rows.append(rework)
            order["重领单号"] = rework.get("单号")
            order["status"] = "定位已结"
            order["状态"] = "定位已结"
            order["加载安排"] = f"实际加载已重领至 {rework.get('单号')}"
            return _order_view(rework), (
                f"已按更正工况 {superseded_by.get('工况编号')}（{superseded_by.get('工况版本')}）"
                f"重领，复测单 {rework.get('单号')} 进入维修待办；"
                f"原单 {order.get('单号')} 不加载的杆件定位仍由接手人负责"
            )

        if resolved == "完成补测":
            if status not in ("待加载", "已领取", "定位已验收"):
                return _order_view(order), f"复测单当前为{status}，不能提交补测结果"
            order["status"] = "已补测"
            order["状态"] = "已补测"
            return _order_view(order), f"{order.get('单号')} 补测结果已登记"

        if resolved == "纳入补测范围":
            if status == "已关闭":
                return _order_view(order), "复测单已关闭，不能纳入补测范围"
            if not plan_no:
                return _order_view(order), "请选择维修方案编号后再纳入补测范围"
            plan = store.find("repair_plan", _as_int(plan_no)) if str(plan_no).isdigit() else None
            if plan is None:
                plan = store.find_by_field("repair_plan", "方案编号", plan_no)
            if plan is None:
                return _order_view(order), f"维修方案 {plan_no} 不存在，无法纳入补测范围"
            order["关联方案"] = plan.get("方案编号")
            order["纳入范围"] = True
            return _order_view(order), (
                f"复测单 {order.get('单号')} 已纳入维修方案 {plan.get('方案编号')} 的补测范围："
                f"{order.get('区段')}{order.get('加载工况')}，"
                f"依据 {order.get('提出轮次')} 挠度 {order.get('最大挠度')}、"
                f"残余变形 {order.get('残余变形')}"
            )

        if resolved == "关闭复测单":
            if status == "已关闭":
                return _order_view(order), f"复测单 {order.get('单号')} 已经是已关闭"
            if order.get("未领取范围") and status not in ("已补测",):
                return _order_view(order), (
                    f"复测单 {order.get('单号')} 仍有未领取范围"
                    f"（{'、'.join(order.get('未领取范围') or [])}），不能关闭"
                )
            order["status"] = "已关闭"
            order["状态"] = "已关闭"
            order["关闭原因"] = remark or "补测完成"
            return _order_view(order), f"复测单 {order.get('单号')} 已关闭"

        return _order_view(order), f"动作「{action}」不属于复测单可执行范围"


def _format_condition(cond: dict[str, Any] | None) -> str:
    if not cond:
        return ""
    return (
        f"{cond.get('工况编号')}（{cond.get('工况版本')}）"
        f"{cond.get('加载位置')}"
    )


# ---------------------------------------------------------------------------
# 维修方案联动：把复测动作挂到方案上的查询
# ---------------------------------------------------------------------------

def plan_retest_panel(plan_ref: Any) -> dict[str, Any]:
    """维修方案列表右侧的复测待办面板。"""
    plan = None
    if str(plan_ref).isdigit():
        plan = store.find("repair_plan", _as_int(plan_ref))
    if plan is None:
        plan = store.find_by_field("repair_plan", "方案编号", str(plan_ref))
    if plan is None:
        return {"ok": False, "message": f"维修方案 {plan_ref} 不存在", "plan": None, "orders": []}
    plan_no = plan.get("方案编号")
    orders = list_orders()
    todo = repair_todo(plan_no=plan_no)
    return {
        "ok": True,
        "plan": plan,
        "orders": orders,
        "todo": todo,
        "message": todo["message"],
    }

"""复测单 API：荷载试验加载工况对照板、发单、维修待办与维修方案联动。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services import retest_order as retest

router = APIRouter(prefix="/api/retest", tags=["荷载试验复测"])


class CreateOrderPayload(BaseModel):
    test_id: int | None = None
    condition_id: str | None = None
    span: str | None = None
    submitter: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)


class OrderActionPayload(BaseModel):
    action: str
    receiver: str | None = None
    plan_no: str | None = None
    remark: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)


def _merge(body: CreateOrderPayload) -> dict[str, Any]:
    data = dict(body.values or {})
    for key, value in {
        "test_id": body.test_id,
        "condition_id": body.condition_id,
        "span": body.span,
        "提交人": body.submitter,
    }.items():
        if value is not None:
            data[key] = value
    return data


@router.get("/board")
def board(test_id: int = Query(..., description="荷载试验 ID"),
          span: str | None = None,
          selected: str | None = Query(default=None, description="预览选中的工况编号")) -> dict[str, Any]:
    """加载工况对照板：同一试验的区段、工况、各轮挠度与残余变形并列。"""
    return retest.board(test_id, span, selected=selected)


@router.get("/conditions")
def conditions(test_id: int | None = None, span: str | None = None,
               load_case: str | None = None) -> dict[str, Any]:
    """工况原始列表，供维修方案选择补测范围。"""
    rows = retest.list_conditions(test_id=test_id, span=span, load_case=load_case)
    return {"items": rows, "total": len(rows)}


@router.post("/orders")
def create_order(body: CreateOrderPayload) -> dict[str, Any]:
    """把对照板选定的区段与工况下发为复测单；重试沿用首张单。"""
    return retest.create_order(_merge(body))


@router.get("/orders")
def list_orders(test_id: int | None = None, bridge: str | None = None,
                status: str | None = None, include_closed: bool = True) -> dict[str, Any]:
    rows = retest.list_orders(test_id=test_id, bridge=bridge, status=status,
                              include_closed=include_closed)
    return {"items": rows, "total": len(rows)}


@router.get("/orders/{order_id}")
def get_order(order_id: int) -> dict[str, Any]:
    order = retest.get_order(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"复测单 {order_id} 不存在")
    return order


@router.post("/orders/{order_id}/actions")
def order_action(order_id: int, body: OrderActionPayload) -> dict[str, Any]:
    data = dict(body.values or {})
    for key, value in {
        "接收人": body.receiver,
        "方案编号": body.plan_no,
        "备注说明": body.remark,
    }.items():
        if value is not None:
            data[key] = value
    entry, message = retest.order_action(order_id, body.action, data)
    return {"ok": entry is not None, "message": message, "order": entry}


@router.get("/todo")
def repair_todo(bridge: str | None = None, plan_no: str | None = None,
                include_closed: bool = False) -> dict[str, Any]:
    """维修待办：尚未领取的补测范围；已接手的单也保留更正版待重领项。"""
    return retest.repair_todo(bridge=bridge, plan_no=plan_no, include_closed=include_closed)


@router.get("/plans/{plan_ref}/panel")
def plan_panel(plan_ref: str) -> dict[str, Any]:
    """维修方案列表的复测联动面板：可纳入的补测工况与未领取范围。"""
    return retest.plan_retest_panel(plan_ref)

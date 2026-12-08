"""复测单领域测试：对照板、幂等发单、更正版交接、重开不串工况。"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
tmpdir = tempfile.mkdtemp(prefix="test_retest_")
os.environ.setdefault("WORKBENCH_DB", os.path.join(tmpdir, "workbench.sqlite3"))

import pytest

from app.services import retest_order as retest


@pytest.fixture(autouse=True)
def clean_orders():
    from app.store import store
    with store.edit(retest.ORDER_MODULE):
        store.rows(retest.ORDER_MODULE).clear()
    yield


def _issue(condition="COND-001", span="第三跨"):
    result = retest.create_order({
        "test_id": 3, "condition_id": condition, "span": span, "提交人": "冯工",
    })
    assert result["ok"], result["message"]
    return result["order"]


class TestBoard:
    def test_board_lists_both_conditions_and_rounds(self):
        board = retest.board(3, "第三跨")
        assert board["ok"]
        numbers = {item["工况编号"] for item in board["conditions"]}
        assert numbers == {"COND-001", "COND-002", "COND-003"}
        # 同一试验下的两个复测工况都在对照板上
        load_cases = {item["加载工况"] for item in board["conditions"]}
        assert load_cases == {"第三跨偏载", "左侧均载"}

    def test_board_shows_round_values(self):
        board = retest.board(3, "第三跨")
        by_no = {item["工况编号"]: item for item in board["conditions"]}
        assert by_no["COND-001"]["轮次"] == "第1轮"
        assert by_no["COND-001"]["最大挠度"] == "62mm"
        assert by_no["COND-001"]["残余变形"] == "8.5mm"
        assert by_no["COND-002"]["轮次"] == "第2轮"
        assert by_no["COND-003"]["工况版本"] == "V2"
        assert by_no["COND-001"]["被替代"] is True

    def test_board_preview_selection_marks_unselected(self):
        board = retest.board(3, "第三跨", selected="COND-001")
        by_no = {item["工况编号"]: item for item in board["conditions"]}
        assert by_no["COND-001"]["是否选中"] is True
        assert by_no["COND-002"]["是否选中"] is False
        assert "左侧均载" in board["unselected_conditions"]


class TestIssue:
    def test_issue_selected_condition(self):
        order = _issue()
        assert order["状态"] == "待领取"
        assert order["工况编号"] == "COND-001"
        assert order["区段"] == "第三跨"
        assert order["最大挠度"] == "62mm"
        assert order["残余变形"] == "8.5mm"
        assert order["提出轮次"] == "第1轮"

    def test_retry_issues_only_once(self):
        first = _issue()
        again = retest.create_order({
            "test_id": 3, "condition_id": "COND-001", "span": "第三跨",
        })
        assert again["ok"] and again["duplicate"] is True
        assert again["order"]["单号"] == first["单号"]
        assert len(retest.list_orders(test_id=3)) == 1

    def test_unselected_condition_cannot_be_arranged(self):
        _issue()
        blocked = retest.create_order({
            "test_id": 3, "condition_id": "COND-002", "span": "第三跨",
        })
        assert blocked["ok"] is False
        assert "未选中" in blocked["message"]
        assert len(retest.list_orders(test_id=3)) == 1
        assert retest.list_orders(test_id=3)[0]["工况编号"] == "COND-001"

    def test_condition_from_other_test_is_rejected(self):
        result = retest.create_order({
            "test_id": 1, "condition_id": "COND-001", "span": "第三跨",
        })
        assert result["ok"] is False
        assert "不属于该荷载试验" in result["message"]


class TestCorrectionHandover:
    def _claim_and_survey(self):
        order = _issue()
        oid = order["id"]
        retest.order_action(oid, "领取", {"接收人": "李工"})
        retest.order_action(oid, "提交实地定位验收", {})
        return oid

    def test_old_order_keeps_non_loading_scope(self):
        oid = self._claim_and_survey()
        view = retest.get_order(oid)
        assert view["已更正"] is True
        assert view["更正后工况"]["工况编号"] == "COND-003"
        assert view["仍由接手人负责"] == ["杆件定位", "定位记录复核"]
        assert view["需按更正工况重领"] == ["实际加载", "挠度复测", "残余变形复测"]
        assert "右侧翼缘" in view["下一次加载归属"]
        assert "左侧翼缘" in view["冲突提示"]

    def test_load_application_on_old_condition_is_refused(self):
        oid = self._claim_and_survey()
        order, message = retest.order_action(oid, "申请实际加载", {})
        assert "未受理" in message
        assert order["状态"] == "定位已验收"
        assert order["加载申请时间"] == ""

    def test_settle_survey_then_reclaim(self):
        oid = self._claim_and_survey()
        order, message = retest.order_action(oid, "先结定位", {})
        assert order["状态"] == "定位已结"
        assert "接手人「李工」" in message

        rework, message = retest.order_action(oid, "按更正工况重领", {})
        assert rework["工况编号"] == "COND-003"
        assert rework["加载位置"] == "第三跨右侧翼缘"
        assert rework["是否重领单"] is True
        assert rework["承接范围"] == ["实际加载", "挠度复测", "残余变形复测"]
        assert retest.get_order(oid)["状态"] == "定位已结"

    def test_reclaim_retry_only_once(self):
        oid = self._claim_and_survey()
        retest.order_action(oid, "先结定位", {})
        first, _ = retest.order_action(oid, "按更正工况重领", {})
        again, message = retest.order_action(oid, "按更正工况重领", {})
        assert again["单号"] == first["单号"]
        assert "重试未重复发单" in message
        assert len(retest.list_orders(test_id=3)) == 2

    def test_reopen_keeps_condition(self):
        oid = self._claim_and_survey()
        retest.order_action(oid, "先结定位", {})
        retest.order_action(oid, "按更正工况重领", {})
        reopened, message = retest.order_action(oid, "重新打开复测单", {})
        assert reopened["工况编号"] == "COND-001"
        assert "不得改选其它工况" in message
        # 未领取范围仍能在维修待办里看到（由重领单承接，原单不重复派）。
        todo = retest.repair_todo(test_id=3)
        assert all(order["工况编号"] != "COND-002" for order in todo["orders"])


class TestRepairTodo:
    def test_todo_lists_unclaimed_scope_after_claim(self):
        oid = _issue()["id"]
        retest.order_action(oid, "领取", {"接收人": "李工"})
        todo = retest.repair_todo()
        assert todo["pending_count"] == 1
        assert todo["orders"][0]["未领取范围"] == ["杆件定位", "定位记录复核", "实际加载", "挠度复测", "残余变形复测"]

    def test_include_in_repair_plan_records_basis(self):
        order = _issue()
        _, message = retest.order_action(order["id"], "纳入补测范围", {"方案编号": "REPA-002"})
        assert "REPA-002" in message
        assert "第1轮" in message
        assert "62mm" in message and "8.5mm" in message
        panel = retest.plan_retest_panel("REPA-002")
        assert panel["ok"]
        assert any(row["纳入范围"] for row in panel["orders"])

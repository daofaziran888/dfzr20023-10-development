"""整改代办签收链路测试 —— 甲乙丙 / A19 / A20 完整演练与合规不变量。

覆盖：
- 场景种子（在途 A19、仅打开的 A20、南北两份委托、甲→丙生效转交）；
- 断线凭令牌重开查结果；
- 南区委托签北区通知越权拒绝；交接后甲的旧北区委托新签 A20 持有人不匹配；
- 乙凭纸单事实补交 A19 成功，回执写明实际经办与授权来源；纸单核销；
- 同令牌幂等重放、另一设备/新令牌重复提交被拦截，回执始终只有一笔；
- 丙接管读取回执、报告纸单待核销情况并生成后续整改依据；丙本人签收 A20 闭环；
- 历史签字不被转交/换发改写；重置可反复演练。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class AgentSignScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tempdir = tempfile.TemporaryDirectory()
        db_path = str(Path(cls.tempdir.name) / "workbench.sqlite3")
        # 显式把全局 store 单例切换到本类专属库，保证与其他测试模块同进程运行时隔离。
        with patch.dict(os.environ, {"WORKBENCH_DB": db_path}):
            from app.store import store
            store.rebind(db_path)
            from app.main import app
            cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.tempdir.cleanup()

    def post(self, path: str, body: dict) -> dict:
        resp = self.client.post(path, json=body)
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def get(self, path: str) -> dict:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    # ------------------------------------------------------------ 初始场景
    def test_01_board_seeds_the_scripted_scenario(self):
        data = self.get("/api/agent/scenario")
        self.assertTrue(data["ok"])
        nos = {n["通知编号"]: n for n in data["notices"]}
        self.assertEqual(set(nos), {"A19", "A20"})
        self.assertEqual(nos["A19"]["责任范围"], "北区")
        self.assertEqual(nos["A19"]["签收状态"], "签收在途")
        self.assertEqual(nos["A19"]["纸单核销状态"], "待核销")
        self.assertEqual(nos["A20"]["签收状态"], "未签收")
        self.assertEqual(nos["A20"]["current_holder"], "丙")
        # A20 只有乙电脑的打开记录
        opens = [o for o in data["opens"] if o["通知编号"] == "A20"]
        self.assertEqual(len(opens), 1)
        self.assertEqual(opens[0]["设备标识"], "DEV-YI-PC-01")
        # 两份授权：北区（可用于 A19）与南区（不能用于北区）
        grants = {g["委托编号"]: g for g in data["grants"]}
        self.assertEqual(grants["WT-JIA-YI-BEI-2026"]["授权区域"], "北区")
        self.assertEqual(grants["WT-JIA-YI-NAN-2025"]["授权区域"], "南区")
        self.assertEqual(grants["WT-JIA-YI-NAN-2025"]["委托人"], "甲")
        # A19 在途回执与令牌
        r19 = next(r for r in data["receipts"] if r["通知编号"] == "A19")
        self.assertEqual(r19["状态"], "在途")
        self.assertEqual(r19["幂等令牌"], "SIGN-A19-YI-20261204-01")
        self.assertEqual(r19["授权来源"], "WT-JIA-YI-BEI-2026")
        # 转交已生效、待丙接管；证照模块北区证持有人已是丙
        t = data["transfers"][0]
        self.assertEqual(t["转交编号"], "ZZ-CERT-20261205-01")
        self.assertEqual((t["原持有人"], t["新持有人"], t["接管状态"]), ("甲", "丙", "待接管"))
        cert_b = next(c for c in data["certificates"] if c["证照编号"] == "CERT-YZ-B-2024-019")
        self.assertEqual(cert_b["持有人"], "丙")
        # 页面说明必须讲清谁还能按原通知签收、谁确认后续整改
        guidance = data["guidance"]
        self.assertIn("乙", guidance["headline"])
        self.assertIn("丙", guidance["headline"])
        signers = {item["notice"]: item for item in guidance["who_can_sign_original_notice"]}
        self.assertIn("乙", signers["A19"]["who"])
        self.assertIn("丙", signers["A20"]["who"])
        self.assertEqual(guidance["who_confirms_followup"]["who"], "丙")

    # ------------------------------------------------------------ 断线重开
    def test_02_original_handler_reopens_inflight_by_token(self):
        data = self.get("/api/agent/receipts/SIGN-A19-YI-20261204-01")
        self.assertTrue(data["ok"], data)
        receipt = data["receipt"]
        self.assertEqual(receipt["回执编号"], "HZ-A19-20261204-001")
        self.assertEqual(receipt["状态"], "在途")
        # 凭回执编号同样可查（换查询入口，不产生新单）
        again = self.get("/api/agent/receipts/HZ-A19-20261204-001")
        self.assertTrue(again["ok"])
        self.assertEqual(again["receipt"]["id"], receipt["id"])
        # 未知令牌给出可读结论
        missing = self.get("/api/agent/receipts/NO-SUCH-TOKEN")
        self.assertFalse(missing["ok"])
        self.assertIn("未找到", missing["message"])

    def test_03_prepare_returns_same_inflight_from_any_device(self):
        data = self.post("/api/agent/prepare", {
            "notice_no": "A19", "agent": "乙",
            "device_id": "DEV-OTHER-LAPTOP", "device_name": "另一台电脑",
        })
        self.assertTrue(data["ok"], data)
        self.assertTrue(data.get("resumed"))
        self.assertEqual(data["receipt"]["回执编号"], "HZ-A19-20261204-001")
        board = self.get("/api/agent/scenario")
        self.assertEqual(len([r for r in board["receipts"] if r["通知编号"] == "A19"]), 1)

    # ------------------------------------------------------------ 越权拒绝
    def test_04_south_delegation_cannot_sign_north_a20(self):
        preview = self.get(
            "/api/agent/authority?notice_no=A20&agent=乙&grant_no=WT-JIA-YI-NAN-2025"
        )
        self.assertFalse(preview["ok"])
        codes = {c["code"]: c for c in preview["checks"]}
        self.assertFalse(codes["scope_match"]["ok"])
        self.assertIn("南区", codes["scope_match"]["detail"])
        self.assertIn("北区", codes["scope_match"]["detail"])
        # 正式提交同样拒绝受理，并留拒绝记录
        resp = self.post("/api/agent/sign/submit", {
            "notice_no": "A20", "agent": "乙", "grant_no": "WT-JIA-YI-NAN-2025",
            "device_id": "DEV-YI-PC-01", "device_name": "乙的办公电脑",
            "channel": "电脑端",
        })
        self.assertFalse(resp["ok"])
        self.assertIn("越权", resp["message"])
        board = self.get("/api/agent/scenario")
        self.assertEqual([r for r in board["receipts"] if r["通知编号"] == "A20"], [])
        self.assertEqual(
            next(n for n in board["notices"] if n["通知编号"] == "A20")["签收状态"], "未签收"
        )
        attempt = board["attempts"][-1]
        self.assertEqual(attempt["受理结果"], "拒绝受理")
        self.assertEqual(attempt["通知编号"], "A20")

    def test_05_old_north_grant_new_sign_after_transfer_fails_holder_match(self):
        # 范围匹配北区，但委托人甲已不是现行持有人（丙已生效接管前的登记状态）
        resp = self.post("/api/agent/sign/submit", {
            "notice_no": "A20", "agent": "乙", "grant_no": "WT-JIA-YI-BEI-2026",
            "device_id": "DEV-YI-PC-01", "channel": "电脑端",
        })
        self.assertFalse(resp["ok"])
        codes = {c["code"]: c for c in resp["checks"]}
        self.assertTrue(codes["scope_match"]["ok"])
        self.assertFalse(codes["holder_current"]["ok"])
        self.assertIn("丙", codes["holder_current"]["detail"])

    # ------------------------------------------------------------ A19 补交成功
    def test_06_backfill_a19_with_paper_facts_produces_receipt(self):
        resp = self.post("/api/agent/sign/submit", {
            "notice_no": "A19", "agent": "乙",
            "token": "SIGN-A19-YI-20261204-01",
            "grant_no": "WT-JIA-YI-BEI-2026",
            "device_id": "DEV-YI-FIELD-07", "device_name": "乙的现场签收终端",
            "channel": "纸单补交",
            "actual_step": "现场接收A19整改纸单，核对通知号与整改事项后补交签收",
            "handled_at": "2026-12-04 09:40:00",
            "paper_no": "ZP-A19-20261204-01",
            "write_off_paper": False,
        })
        self.assertTrue(resp["ok"], resp)
        receipt = resp["receipt"]
        self.assertEqual(receipt["状态"], "已签收")
        self.assertEqual(receipt["回执编号"], "HZ-A19-20261204-001")
        self.assertEqual(receipt["实际经办人"], "乙")
        self.assertEqual(receipt["授权来源"], "WT-JIA-YI-BEI-2026")
        self.assertEqual(receipt["实际经办时间"], "2026-12-04 09:40:00")
        self.assertIsNotNone(receipt["签收时间"])
        # 授权快照保留甲/北区/证照，历史链条不随后续转交改变
        snap = receipt["授权快照"]
        self.assertEqual((snap["委托人"], snap["授权区域"], snap["授权证照编号"]),
                         ("甲", "北区", "CERT-YZ-B-2024-019"))
        board = self.get("/api/agent/scenario")
        n19 = next(n for n in board["notices"] if n["通知编号"] == "A19")
        self.assertEqual(n19["签收状态"], "已签收")
        self.assertEqual(n19["签收回执编号"], "HZ-A19-20261204-001")
        # 未显式核销前，纸单仍待核销（系统能查出乙的核销义务）
        self.assertEqual(n19["纸单核销状态"], "待核销")

    def test_07_write_off_a19_paper(self):
        resp = self.post("/api/agent/paper/write-off", {
            "notice_no": "A19", "operator": "乙",
        })
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["notice"]["纸单核销状态"], "已核销")
        self.assertEqual(resp["notice"]["纸单核销人"], "乙")

    # ------------------------------------------------------------ 幂等与唯一
    def test_08_same_token_replay_is_idempotent(self):
        resp = self.post("/api/agent/sign/submit", {
            "notice_no": "A19", "agent": "乙",
            "token": "SIGN-A19-YI-20261204-01",
            "grant_no": "WT-JIA-YI-BEI-2026",
            "channel": "纸单补交",
            "handled_at": "2026-12-04 09:40:00",
            "paper_no": "ZP-A19-20261204-01",
        })
        self.assertTrue(resp["ok"], resp)
        self.assertTrue(resp.get("idempotent"))
        board = self.get("/api/agent/scenario")
        self.assertEqual(len([r for r in board["receipts"] if r["通知编号"] == "A19"]), 1)

    def test_09_duplicate_submit_from_another_device_blocked(self):
        resp = self.post("/api/agent/sign/submit", {
            "notice_no": "A19", "agent": "乙",
            "token": "SIGN-A19-NEW-DEVICE-99",
            "grant_no": "WT-JIA-YI-BEI-2026",
            "device_id": "DEV-YI-NEW-TABLET", "device_name": "乙的新平板",
            "channel": "现场设备",
        })
        self.assertFalse(resp["ok"])
        self.assertTrue(resp.get("duplicate"))
        self.assertIn("一位有效经办人", resp["message"])
        board = self.get("/api/agent/scenario")
        self.assertEqual(len([r for r in board["receipts"] if r["通知编号"] == "A19"]), 1)
        self.assertGreaterEqual(len(board["attempts"]), 1)

    # ------------------------------------------------------------ 丙接管
    def test_10_bing_takes_over_and_reads_receipts(self):
        resp = self.post("/api/agent/transfer/1/takeover", {"operator": "丙"})
        self.assertTrue(resp["ok"], resp)
        facts = resp["facts"]
        signed_nos = [r["通知编号"] for r in facts["已签收回执"]]
        self.assertIn("A19", signed_nos)
        self.assertEqual(facts["待核销纸单"], [])  # test_07 已核销
        self.assertIn("HZ-A19-20261204-001", "；".join(facts["后续整改依据"]))
        self.assertEqual(facts["未签收通知"], ["A20"])
        # 丙凭 A19 回执事实创建了后续整改任务
        self.assertEqual(len(resp["created"]), 1)
        task = resp["created"][0]
        self.assertEqual(task["通知编号"], "A19")
        self.assertEqual(task["责任人"], "丙")
        self.assertEqual(task["依据回执编号"], "HZ-A19-20261204-001")
        self.assertIn("乙", task["依据事实"])
        self.assertIn("WT-JIA-YI-BEI-2026", task["依据事实"])
        board = self.get("/api/agent/scenario")
        t = next(t for t in board["transfers"] if t["id"] == 1)
        self.assertEqual(t["接管状态"], "已接管")
        self.assertEqual(t["接管人"], "丙")

    def test_11_takeover_rejects_wrong_operator(self):
        resp = self.post("/api/agent/transfer/1/takeover", {"operator": "乙"})
        self.assertFalse(resp["ok"])
        self.assertIn("接管被拒绝", resp["message"])

    def test_12_bing_self_signs_a20_as_current_holder(self):
        resp = self.post("/api/agent/sign/submit", {
            "notice_no": "A20", "agent": "丙",
            "device_id": "DEV-BING-WORKBENCH", "device_name": "丙的证照工作台",
            "channel": "持有人本人办理",
            "actual_step": "丙以现行证照持有人身份签收 A20，确认后续整改责任",
        })
        self.assertTrue(resp["ok"], resp)
        receipt = resp["receipt"]
        self.assertEqual(receipt["实际经办人"], "丙")
        self.assertIn("持有人本人", receipt["授权来源"])
        # 再次接管：补建 A20 整改任务，且不重复建 A19
        again = self.post("/api/agent/transfer/1/takeover", {"operator": "丙"})
        self.assertTrue(again["ok"], again)
        task_nos = {f["通知编号"] for f in again["followups"]}
        self.assertEqual(task_nos, {"A19", "A20"})
        a20_task = next(f for f in again["followups"] if f["通知编号"] == "A20")
        self.assertEqual(a20_task["责任人"], "丙")
        # 启动 A19 整改
        start = self.post(f"/api/agent/followup/{a20_task['id']}/start", {"operator": "丙"})
        self.assertTrue(start["ok"], start)
        self.assertEqual(start["task"]["状态"], "整改中")

    # ------------------------------------------------------------ 历史不可变
    def test_13_transfer_did_not_rewrite_history(self):
        board = self.get("/api/agent/scenario")
        r19 = next(r for r in board["receipts"] if r["回执编号"] == "HZ-A19-20261204-001")
        # A19 历史经办人仍是乙，授权来源仍是甲出具的北区委托
        self.assertEqual(r19["实际经办人"], "乙")
        self.assertEqual(r19["授权来源"], "WT-JIA-YI-BEI-2026")
        self.assertEqual(r19["授权快照"]["委托人"], "甲")
        # 证照当前持有人是丙，但证照沿革保留甲→丙轨迹
        cert_b = next(c for c in board["certificates"] if c["证照编号"] == "CERT-YZ-B-2024-019")
        self.assertEqual(cert_b["持有人"], "丙")
        self.assertIn("甲", [h["持有人"] for h in cert_b["持有人沿革"]])
        self.assertIn("丙", [h["持有人"] for h in cert_b["持有人沿革"]])
        # 合规检查 A19/A20 的责任人仍为甲（检查部门确认的原始责任）
        audits = self.get("/api/audit_check?size=200")
        rows = {a["通知编号"]: a for a in audits["items"] if a.get("通知编号") in ("A19", "A20")}
        self.assertEqual(rows["A19"]["责任人"], "甲")
        self.assertEqual(rows["A20"]["责任人"], "甲")
        self.assertEqual(rows["A19"]["责任范围"], "北区")

    # ------------------------------------------------------------ 重置
    def test_14_reset_restores_initial_scenario(self):
        resp = self.post("/api/agent/reset", {})
        self.assertTrue(resp["ok"])
        data = resp
        r19 = next(r for r in data["receipts"] if r["通知编号"] == "A19")
        self.assertEqual(r19["状态"], "在途")
        self.assertIsNone(r19["实际经办人"])
        self.assertEqual(data["attempts"], [])
        t = data["transfers"][0]
        self.assertEqual(t["接管状态"], "待接管")
        self.assertEqual(data["followups"], [])
        n20 = next(n for n in data["notices"] if n["通知编号"] == "A20")
        self.assertEqual(n20["签收状态"], "未签收")
        # 重置后整条链路可再跑一遍（幂等演练能力）
        backfill = self.post("/api/agent/sign/submit", {
            "notice_no": "A19", "agent": "乙",
            "token": "SIGN-A19-YI-20261204-01",
            "grant_no": "WT-JIA-YI-BEI-2026",
            "handled_at": "2026-12-04 09:40:00",
            "paper_no": "ZP-A19-20261204-01",
        })
        self.assertTrue(backfill["ok"], backfill)

    def test_15_register_transfer_reads_receipt_summary_and_updates_cert(self):
        self.post("/api/agent/reset", {})
        # 证照管理员对北区证再登记一次转交；登记时跨模块读取该证下 A19/A20 回执摘要
        resp = self.post("/api/agent/transfer/register", {
            "cert_no": "CERT-YZ-B-2024-019",
            "from_holder": "丙", "to_holder": "丁",
            "operator": "证照管理员·测试",
        })
        self.assertTrue(resp["ok"], resp)
        t = resp["transfer"]
        self.assertTrue(t["转交编号"].startswith("ZZ-CERT-"))
        summary_nos = {s["通知编号"] for s in t["登记时回执摘要"]}
        self.assertEqual(summary_nos, {"A19", "A20"})
        board = self.get("/api/agent/scenario")
        cert_b = next(c for c in board["certificates"] if c["证照编号"] == "CERT-YZ-B-2024-019")
        self.assertEqual(cert_b["持有人"], "丁")
        self.assertIn("丁", [h["持有人"] for h in cert_b["持有人沿革"]])
        # 原持有人与证照当前持有人不一致时拒绝登记
        bad = self.post("/api/agent/transfer/register", {
            "cert_no": "CERT-YZ-B-2024-019",
            "from_holder": "甲", "to_holder": "戊",
        })
        self.assertFalse(bad["ok"])
        self.assertIn("持有人", bad["message"])

    def test_16_record_open_is_not_a_signature(self):
        before = self.get("/api/agent/scenario")
        opens_before = len(before["opens"])
        resp = self.post("/api/agent/open", {
            "notice_no": "A20", "agent": "乙",
            "device_id": "DEV-YI-LAPTOP-2", "device_name": "乙的另一台笔记本",
        })
        self.assertTrue(resp["ok"], resp)
        after = self.get("/api/agent/scenario")
        self.assertEqual(len(after["opens"]), opens_before + 1)
        # 打开记录不产生回执，A20 仍未签收
        self.assertEqual([r for r in after["receipts"] if r["通知编号"] == "A20"], [])
        n20 = next(n for n in after["notices"] if n["通知编号"] == "A20")
        self.assertEqual(n20["签收状态"], "未签收")


if __name__ == "__main__":
    unittest.main(verbosity=2)

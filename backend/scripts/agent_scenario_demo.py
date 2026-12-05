#!/usr/bin/env python3
"""整改代办签收场景演练脚本（仅用标准库，对运行中的后端发 HTTP 请求）。

用法：
    # 先启动后端：cd backend && ./run.sh
    python3 scripts/agent_scenario_demo.py [BASE_URL]

脚本按需求脚本顺序走一遍：
    初始态（甲离岗、A19 在途、A20 仅乙电脑打开、甲→丙转交已生效）
 1. 乙凭令牌断线重开 A19 查结果；
 2. 乙凭纸单通知号/实际经办时间补交 A19（北区委托，核验通过）；
 3. 乙核销 A19 纸单；
 4. 乙持甲的南区委托尝试签北区 A20 -> 越权拒绝受理；
 5. 同令牌重放幂等返回；另一设备新令牌重复提交 -> 唯一经办人拦截；
 6. 丙在证照工作台办理接管，读取回执，回答“乙是否还需核销纸单/丙凭哪份事实整改”；
 7. 丙以现行持有人本人签收 A20，再次接管补齐 A20 整改任务。
每一步都打印服务端消息；关键断言失败时以非零码退出。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
API = f"{BASE}/api/agent"
FAILURES: list[str] = []


def call(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        f"{API}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode("utf-8"))


def check(name: str, condition: bool, detail: str = "") -> None:
    flag = "PASS" if condition else "FAIL"
    print(f"[{flag}] {name}" + (f" —— {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(name)


def step(title: str) -> None:
    print(f"\n===== {title} =====")


def main() -> int:
    health = call("GET", "/scenario")
    if not health.get("ok"):
        print(f"后端未就绪或 /api/agent/scenario 不可用：{health}")
        return 2

    board = health
    print("场景时间：", board["server_time"])
    print("页面说明：", board["guidance"]["headline"])

    # 0. 初始状态断言
    notices = {n["通知编号"]: n for n in board["notices"]}
    check("初始 A19 在途", notices["A19"]["签收状态"] == "签收在途")
    check("初始 A20 未签收（仅打开）", notices["A20"]["签收状态"] == "未签收")
    check("A20 有乙电脑打开记录", any(o["设备标识"] == "DEV-YI-PC-01" for o in board["opens"]))
    check("转交甲→丙已生效待接管", board["transfers"][0]["接管状态"] == "待接管")

    # 1. 断线重开
    step("步骤1 乙凭签收令牌断线重开 A19 查结果")
    reopened = call("GET", "/receipts/SIGN-A19-YI-20261204-01")
    print(reopened.get("message"))
    check("重开返回同一在途回执", reopened.get("ok") and reopened["receipt"]["回执编号"] == "HZ-A19-20261204-001")

    # 2. 补交 A19
    step("步骤2 乙凭纸单事实补交 A19（北区委托核验）")
    backfill = call("POST", "/sign/submit", {
        "notice_no": "A19", "agent": "乙",
        "token": "SIGN-A19-YI-20261204-01",
        "grant_no": "WT-JIA-YI-BEI-2026",
        "device_id": "DEV-YI-FIELD-07", "device_name": "乙的现场签收终端",
        "channel": "纸单补交",
        "actual_step": "现场接收A19整改纸单，核对通知号与整改事项后补交签收",
        "handled_at": "2026-12-04 09:40:00",
        "paper_no": "ZP-A19-20261204-01",
    })
    print(backfill.get("message"))
    if not backfill.get("ok"):
        for c in backfill.get("checks", []):
            print("   核验", c["ok"], c["label"], "::", c["detail"])
    check("A19 补交成功", backfill.get("ok") is True)
    r19 = backfill.get("receipt", {})
    check("回执写明实际经办人乙", r19.get("实际经办人") == "乙")
    check("回执写明授权来源（北区委托）", r19.get("授权来源") == "WT-JIA-YI-BEI-2026")
    check("回执记录实际经办时间", r19.get("实际经办时间") == "2026-12-04 09:40:00")

    # 3. 核销纸单
    step("步骤3 乙核销 A19 纸单")
    wo = call("POST", "/paper/write-off", {"notice_no": "A19", "operator": "乙"})
    print(wo.get("message"))
    check("A19 纸单核销成功", wo.get("ok") and wo["notice"]["纸单核销状态"] == "已核销")

    # 4. 南区委托越权签 A20
    step("步骤4 乙持甲的南区委托尝试签北区 A20（应拒绝受理）")
    over = call("POST", "/sign/submit", {
        "notice_no": "A20", "agent": "乙",
        "grant_no": "WT-JIA-YI-NAN-2025",
        "device_id": "DEV-YI-PC-01", "device_name": "乙的办公电脑",
        "channel": "电脑端",
    })
    print(over.get("message"))
    check("南区委托签北区被拒绝", over.get("ok") is False and "越权" in over.get("message", ""))
    check("拒绝明细含范围不匹配", any(c["code"] == "scope_match" and not c["ok"] for c in over.get("checks", [])))

    # 5. 幂等与唯一经办人
    step("步骤5 重复提交 / 换设备重开拦截")
    replay = call("POST", "/sign/submit", {
        "notice_no": "A19", "agent": "乙",
        "token": "SIGN-A19-YI-20261204-01",
        "grant_no": "WT-JIA-YI-BEI-2026",
        "handled_at": "2026-12-04 09:40:00", "paper_no": "ZP-A19-20261204-01",
    })
    print("同令牌重放：", replay.get("message"))
    check("同令牌重放幂等返回原回执", replay.get("ok") and replay.get("idempotent") is True)

    other = call("POST", "/sign/submit", {
        "notice_no": "A19", "agent": "乙",
        "token": "SIGN-A19-NEW-DEVICE-99",
        "grant_no": "WT-JIA-YI-BEI-2026",
        "device_id": "DEV-YI-NEW-TABLET", "device_name": "乙的新平板",
        "channel": "现场设备",
    })
    print("换设备新令牌：", other.get("message"))
    check("另一设备重复提交被拦截", other.get("ok") is False and other.get("duplicate") is True)

    board = call("GET", "/scenario")
    a19_count = len([r for r in board["receipts"] if r["通知编号"] == "A19"])
    check("A19 始终只有一笔回执", a19_count == 1, f"actual={a19_count}")
    check("A20 仍无回执", not [r for r in board["receipts"] if r["通知编号"] == "A20"])

    # 6. 丙接管
    step("步骤6 丙在证照工作台办理接管（读取整改代办回执）")
    take = call("POST", "/transfer/1/takeover", {"operator": "丙"})
    print(take.get("message"))
    facts = take.get("facts", {})
    check("接管读取到 A19 回执", any(r["通知编号"] == "A19" for r in facts.get("已签收回执", [])))
    check("乙无待核销纸单", facts.get("待核销纸单") == [])
    check("丙的整改依据含 A19 回执号", "HZ-A19-20261204-001" in "；".join(facts.get("后续整改依据", [])))
    check("A20 被识别为未签收", facts.get("未签收通知") == ["A20"])
    check("为丙创建 A19 后续整改任务", any(t["通知编号"] == "A19" and t["责任人"] == "丙" for t in take.get("created", [])))

    # 7. 丙本人签 A20 + 再次接管
    step("步骤7 丙以现行持有人本人签收 A20，再次接管补齐任务")
    self_a20 = call("POST", "/sign/submit", {
        "notice_no": "A20", "agent": "丙",
        "device_id": "DEV-BING-WORKBENCH", "device_name": "丙的证照工作台",
        "channel": "持有人本人办理",
        "actual_step": "丙以现行证照持有人身份签收 A20，确认后续整改责任",
    })
    print(self_a20.get("message"))
    check("丙本人签收 A20 成功", self_a20.get("ok") and self_a20["receipt"]["实际经办人"] == "丙")
    take2 = call("POST", "/transfer/1/takeover", {"operator": "丙"})
    task_nos = {t["通知编号"] for t in take2.get("followups", [])}
    check("接管后整改任务覆盖 A19+A20", task_nos == {"A19", "A20"}, f"actual={task_nos}")

    # 历史不可变终检
    board = call("GET", "/scenario")
    r19_final = next(r for r in board["receipts"] if r["回执编号"] == "HZ-A19-20261204-001")
    check("历史经办人仍是乙（未被换成丙）", r19_final["实际经办人"] == "乙")
    check("授权来源仍是甲的北区委托", r19_final["授权来源"] == "WT-JIA-YI-BEI-2026")
    cert_b = next(c for c in board["certificates"] if c["证照编号"] == "CERT-YZ-B-2024-019")
    check("证照现行持有人为丙且沿革保留甲", cert_b["持有人"] == "丙" and "甲" in [h["持有人"] for h in cert_b["持有人沿革"]])

    print("\n" + ("=" * 60))
    if FAILURES:
        print(f"演练完成，但有 {len(FAILURES)} 项断言失败：{FAILURES}")
        return 1
    print("场景演练全部断言通过：A19 补交回执→纸单核销→越权/重复拦截→丙接管凭回执整改→A20 丙本人签收。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""整改代办签收领域服务。

职责链路：
1. 按整改通知（A19/A20）核验签收代理 —— 代理范围必须同时匹配
   检查部门在合规检查中确认的责任范围（北区/南区）与证照模块中的证照持有人；
2. 核验通过后按整改通知产出「整改代办回执」，写明实际经办人与授权来源，
   并记录代理人实际办了哪一步（现场接纸、纸单补交等）；
3. 跨模块读取 audit_check（责任范围）与 certificate（持有人/转交）完成权限核验，
   证照管理读取本服务的回执办理转交与接管；
4. 不变量：
   - 一张整改通知只允许一位有效经办人完成，回执唯一；
   - 同令牌重放返回原回执（断线重开查结果），新令牌/另一设备对已签通知不得另起一笔；
   - 交接生效不改写历史签字，证照换发不把历史经办人换成新持有人；
   - 仅打开签收页（有打开记录）不构成签收。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app import agent_scenario as scenario
from app.store import store

NOTICE_KEY = "agent_notice"
GRANT_KEY = "agent_grant"
RECEIPT_KEY = "agent_receipt"
OPEN_KEY = "agent_open"
ATTEMPT_KEY = "agent_attempt"
TRANSFER_KEY = "agent_transfer"
FOLLOWUP_KEY = "rect_followup"

# 检查部门确认的责任范围与授权区域的归一化匹配（精确匹配优先，兼容片区写法）。
REGION_GROUPS: dict[str, set[str]] = {
    "北区": {"北区", "北片区", "北区养殖片区", "北区执法片区", "北区3号网箱海域"},
    "南区": {"南区", "南片区", "南区养殖片区", "南区浮筏海域"},
}


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def region_match(grant_region: str | None, department_scope: str | None) -> bool:
    a = (grant_region or "").strip()
    b = (department_scope or "").strip()
    if not a or not b:
        return False
    if a == b:
        return True
    return b in REGION_GROUPS.get(a, set()) or a in REGION_GROUPS.get(b, set())


class AgentSignService:
    """代办签收核验、回执、纸单核销与证照转交接管。"""

    # ------------------------------------------------------------------ 仓储
    def _rows(self, key: str) -> list[dict[str, Any]]:
        return store.rows(key)

    def _notices(self) -> list[dict[str, Any]]:
        return self._rows(NOTICE_KEY)

    def _grants(self) -> list[dict[str, Any]]:
        return self._rows(GRANT_KEY)

    def _receipts(self) -> list[dict[str, Any]]:
        return self._rows(RECEIPT_KEY)

    def _opens(self) -> list[dict[str, Any]]:
        return self._rows(OPEN_KEY)

    def _attempts(self) -> list[dict[str, Any]]:
        return self._rows(ATTEMPT_KEY)

    def _transfers(self) -> list[dict[str, Any]]:
        return self._rows(TRANSFER_KEY)

    def _followups(self) -> list[dict[str, Any]]:
        return self._rows(FOLLOWUP_KEY)

    def _persist(self, key: str, rows: list[dict[str, Any]]) -> None:
        """在一个写事务内整体替换集合（写事务持有快照直到提交）。"""
        with store.edit(key):
            active = store.rows(key)
            active.clear()
            active.extend(rows)

    # ------------------------------------------------------------------ 查询
    def find_notice(self, notice_no: str | None) -> dict[str, Any] | None:
        key = (notice_no or "").strip()
        if not key:
            return None
        return next(
            (n for n in self._notices() if str(n.get("通知编号")).casefold() == key.casefold()),
            None,
        )

    def find_grant(self, grant_no: str | None) -> dict[str, Any] | None:
        key = (grant_no or "").strip()
        if not key:
            return None
        return next((g for g in self._grants() if g.get("委托编号") == key), None)

    def find_receipt(self, key: str | None) -> dict[str, Any] | None:
        token = (key or "").strip()
        if not token:
            return None
        return next(
            (
                r
                for r in self._receipts()
                if r.get("回执编号") == token or r.get("幂等令牌") == token
            ),
            None,
        )

    def department_scope(self, notice: dict[str, Any]) -> str:
        """跨模块读取合规检查记录中检查部门确认的责任范围。"""
        audits = store.rows("audit_check")
        audit = next((a for a in audits if a.get("id") == notice.get("audit_id")), None)
        if audit is None:
            audit = next(
                (a for a in audits if a.get("通知编号") == notice.get("通知编号")), None
            )
        return str((audit or {}).get("责任范围") or notice.get("责任范围") or "").strip()

    def current_holder(self, notice: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
        """跨模块解析证照当前持有人：优先已生效转交单，其次证照模块的持有人。"""
        cert_no = notice.get("证照编号")
        transfer = next(
            (
                t
                for t in self._transfers()
                if t.get("证照编号") == cert_no and t.get("状态") == "已生效"
            ),
            None,
        )
        if transfer is not None:
            return transfer.get("新持有人"), transfer
        cert = next(
            (c for c in store.rows("certificate") if c.get("证照编号") == cert_no),
            None,
        )
        if cert is not None:
            return cert.get("持有人"), None
        return notice.get("通知时持有人"), None

    def notice_view(self, notice: dict[str, Any]) -> dict[str, Any]:
        receipts = [r for r in self._receipts() if r.get("通知编号") == notice["通知编号"]]
        opens = [o for o in self._opens() if o.get("通知编号") == notice["通知编号"]]
        completed = next((r for r in receipts if r.get("状态") == "已签收"), None)
        inflight = next((r for r in receipts if r.get("状态") == "在途"), None)
        scope = self.department_scope(notice)
        holder, transfer = self.current_holder(notice)
        audits = store.rows("audit_check")
        audit = next((a for a in audits if a.get("id") == notice.get("audit_id")), None)

        hints: list[dict[str, Any]] = []
        if completed is not None:
            hints.append(
                {
                    "key": "signed",
                    "actor": completed.get("实际经办人"),
                    "receipt_no": completed.get("回执编号"),
                    "text": (
                        f"已由 {completed.get('实际经办人')} 完成签收，回执 {completed.get('回执编号')}；"
                        f"实际经办与授权来源已固定，历史签字不因转交/换发改变"
                    ),
                }
            )
        elif inflight is not None:
            hints.append(
                {
                    "key": "complete_inflight",
                    "actor": "乙",
                    "receipt_no": inflight.get("回执编号"),
                    "token": inflight.get("幂等令牌"),
                    "grant_no": inflight.get("授权来源"),
                    "text": (
                        f"在途回执 {inflight.get('回执编号')}（令牌 {inflight.get('幂等令牌')}）："
                        "原经办乙可断线重开查结果，并凭纸单通知号与实际经办时间补交完成；"
                        "按原通知链条与授权快照核验，不需要也不能另起一笔"
                    ),
                }
            )
        else:
            hints.append(
                {
                    "key": "unsigned",
                    "actor": holder,
                    "text": (
                        f"尚无有效签收（{len(opens)} 条页面打开记录不计签收）；交接生效后，"
                        f"应由现行证照持有人 {holder} 本人签收，或由 {holder} 重新出具"
                        f"范围匹配「{scope}」的授权委托后由代理人办理"
                    ),
                }
            )

        view = dict(notice)
        view.update(
            {
                "department_scope": scope,
                "audit_department": (audit or {}).get("检查部门", notice.get("检查部门")),
                "current_holder": holder,
                "transfer_no": transfer.get("转交编号") if transfer else None,
                "receipts": receipts,
                "opens": opens,
                "completed_receipt": completed,
                "inflight_receipt": inflight,
                "hints": hints,
                "paper_pending": notice.get("纸单核销状态") == "待核销",
            }
        )
        return view

    def get_notice_detail(self, notice_no: str) -> dict[str, Any] | None:
        notice = self.find_notice(notice_no)
        return self.notice_view(notice) if notice else None

    def get_receipt(self, key: str) -> dict[str, Any]:
        receipt = self.find_receipt(key)
        if receipt is None:
            return {"ok": False, "message": f"未找到回执或签收令牌：{key}（可在原设备重开签收页后用令牌查询）"}
        return {
            "ok": True,
            "message": f"已重开 {receipt['回执编号']}：当前状态「{receipt.get('状态')}」",
            "receipt": receipt,
        }

    # ------------------------------------------------------------ 权限核验
    @staticmethod
    def _check(code: str, label: str, ok: bool, detail: str) -> dict[str, Any]:
        return {"code": code, "label": label, "ok": bool(ok), "detail": detail}

    @staticmethod
    def _grant_active(grant: dict[str, Any]) -> bool:
        if grant.get("状态") != "有效":
            return False
        today = today_text()
        start = str(grant.get("有效期起") or "")
        end = str(grant.get("有效期止") or "")
        return (not start or start <= today) and (not end or today <= end)

    def evaluate(
        self,
        notice: dict[str, Any],
        agent: str,
        grant_no: str | None = None,
        completion: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """返回逐项核验结果。completion 为在途回执时走“原通知快照链”，
        否则走“当前持有人链”（交接生效后旧委托不能用于新签收）。"""
        agent = (agent or "").strip()
        scope = self.department_scope(notice)
        holder, transfer = self.current_holder(notice)
        checks: list[dict[str, Any]] = [
            self._check(
                "notice",
                "整改通知真实下达",
                True,
                f"{notice.get('通知编号')}｜{notice.get('检查部门')}确认责任范围「{scope}」｜"
                f"关联证照 {notice.get('证照编号')}",
            )
        ]
        grant = self.find_grant(grant_no) if grant_no else None

        if completion is not None:
            chain = "inflight_snapshot"
            snap = completion.get("授权快照") or {}
            gno = grant_no or completion.get("授权来源")
            grant = self.find_grant(gno) if gno else None
            checks.append(
                self._check(
                    "grant_exists",
                    "授权委托可查",
                    grant is not None,
                    f"授权来源 {gno or '（未提供）'}" + ("" if grant else "：委托记录不存在"),
                )
            )
            if grant is not None:
                checks.append(
                    self._check(
                        "grant_active",
                        "委托状态有效且在有效期内",
                        self._grant_active(grant),
                        f"状态={grant.get('状态')}，有效期 {grant.get('有效期起')} 至 {grant.get('有效期止')}",
                    )
                )
                checks.append(
                    self._check(
                        "agent_match",
                        "提交人是授权代理人（且为在途发起经办人）",
                        agent == grant.get("代理人") == completion.get("发起代理人"),
                        f"提交人={agent or '—'}；委托代理人={grant.get('代理人')}；"
                        f"在途发起={completion.get('发起代理人')}",
                    )
                )
                scope_ok = region_match(grant.get("授权区域"), scope)
                checks.append(
                    self._check(
                        "scope_match",
                        "代理范围同时匹配检查部门确认的责任范围",
                        scope_ok,
                        f"委托授权区域「{grant.get('授权区域')}」 vs 检查部门确认范围「{scope}」"
                        + ("" if scope_ok else "：范围不匹配，越权提交不予受理"),
                    )
                )
                holder_ok = (
                    grant.get("委托人") == snap.get("委托人") == notice.get("通知时持有人")
                )
                checks.append(
                    self._check(
                        "holder_snapshot",
                        "授权委托人匹配通知时证照持有人",
                        holder_ok,
                        f"委托委托人={grant.get('委托人')}；回执快照持有人={snap.get('委托人')}；"
                        f"通知时持有人={notice.get('通知时持有人')}",
                    )
                )
                cert_ok = (
                    grant.get("授权证照编号")
                    == notice.get("证照编号")
                    == snap.get("授权证照编号")
                )
                checks.append(
                    self._check(
                        "cert_match",
                        "授权证照与整改通知关联证照一致",
                        cert_ok,
                        f"委托证照={grant.get('授权证照编号')}；通知关联证照={notice.get('证照编号')}",
                    )
                )
            if transfer is not None:
                checks.append(
                    self._check(
                        "transfer_frozen",
                        "交接生效不溯及在途签收（历史链条冻结）",
                        True,
                        f"转交 {transfer.get('转交编号')} 已于 {transfer.get('生效时间')} 生效，"
                        f"现持有人={holder}；本笔在途请求发起于 {completion.get('请求时间')}，"
                        "按原通知与授权快照完成，历史签字保持为乙",
                    )
                )
        elif grant_no:
            chain = "current_holder"
            checks.append(
                self._check(
                    "grant_exists",
                    "授权委托可查",
                    grant is not None,
                    f"授权来源 {grant_no}" + ("" if grant else "：委托记录不存在"),
                )
            )
            if grant is not None:
                checks.append(
                    self._check(
                        "grant_active",
                        "委托状态有效且在有效期内",
                        self._grant_active(grant),
                        f"状态={grant.get('状态')}，有效期 {grant.get('有效期起')} 至 {grant.get('有效期止')}",
                    )
                )
                checks.append(
                    self._check(
                        "agent_match",
                        "提交人是该委托的代理人",
                        agent == grant.get("代理人"),
                        f"提交人={agent or '—'}；委托代理人={grant.get('代理人')}",
                    )
                )
                scope_ok = region_match(grant.get("授权区域"), scope)
                checks.append(
                    self._check(
                        "scope_match",
                        "代理范围匹配检查部门确认的责任范围",
                        scope_ok,
                        f"委托授权区域「{grant.get('授权区域')}」 vs 检查部门确认范围「{scope}」"
                        + ("" if scope_ok else "：甲的南区委托不能用于北区整改通知，越权拒绝受理"),
                    )
                )
                cert_row = next(
                    (c for c in store.rows("certificate") if c.get("证照编号") == grant.get("授权证照编号")),
                    None,
                )
                cert_ok = (
                    grant.get("授权证照编号") == notice.get("证照编号") and cert_row is not None
                )
                checks.append(
                    self._check(
                        "cert_match",
                        "委托证照与整改通知关联证照一致（跨证照模块核验）",
                        cert_ok,
                        f"委托证照={grant.get('授权证照编号')}（证照模块{'存在' if cert_row else '缺失'}）；"
                        f"通知关联证照={notice.get('证照编号')}",
                    )
                )
                holder_ok = grant.get("委托人") == holder
                checks.append(
                    self._check(
                        "holder_current",
                        "授权委托人匹配证照当前持有人（跨证照模块核验）",
                        holder_ok,
                        f"委托委托人={grant.get('委托人')}；证照当前持有人="
                        f"{holder}（转交单 {transfer.get('转交编号') if transfer else '无'}）"
                        + ("" if holder_ok else "：交接生效后原持有人的旧委托不能用于新签收"),
                    )
                )
        else:
            chain = "holder_self"
            self_ok = bool(agent) and agent == holder
            checks.append(
                self._check(
                    "holder_self",
                    "签收人为证照当前持有人本人",
                    self_ok,
                    f"提交人={agent or '—'}；证照当前持有人={holder}"
                    + ("" if self_ok else "：非现行持有人且未提供有效授权委托"),
                )
            )

        passed = all(c["ok"] for c in checks)
        first_fail = next((c for c in checks if not c["ok"]), None)
        return {
            "ok": passed,
            "message": "代理权限核验通过" if passed else (first_fail["detail"] if first_fail else "核验未通过"),
            "checks": checks,
            "chain": chain,
            "grant": grant,
            "current_holder": holder,
            "transfer": transfer,
            "department_scope": scope,
        }

    def authority_preview(self, notice_no: str, agent: str, grant_no: str | None) -> dict[str, Any]:
        notice = self.find_notice(notice_no)
        if notice is None:
            return {"ok": False, "message": f"整改通知不存在：{notice_no}"}
        result = self.evaluate(notice, agent, grant_no)
        result["notice_no"] = notice_no
        return result

    # ------------------------------------------------------------ 打开/会话
    def record_open(self, payload: dict[str, Any]) -> dict[str, Any]:
        notice = self.find_notice(payload.get("notice_no"))
        if notice is None:
            return {"ok": False, "message": f"整改通知不存在：{payload.get('notice_no')}"}
        opens = self._opens()
        row = {
            "id": max((o["id"] for o in opens), default=0) + 1,
            "通知编号": notice["通知编号"],
            "操作人": str(payload.get("agent") or "").strip(),
            "设备标识": payload.get("device_id"),
            "设备名称": payload.get("device_name"),
            "打开时间": now_text(),
            "页面": "整改代办签收页",
            "说明": payload.get("note") or "打开签收页面；仅打开不计为签收",
        }
        opens.append(row)
        self._persist(OPEN_KEY, opens)
        return {
            "ok": True,
            "message": f"已记录 {row['操作人']} 在 {row['设备名称'] or row['设备标识'] or '未知设备'} 打开 "
            f"{notice['通知编号']} 签收页；打开记录不构成签收",
            "open": row,
        }

    def prepare_sign(self, payload: dict[str, Any]) -> dict[str, Any]:
        """发起/重开签收会话：幂等返回已有在途回执，绝不为同一通知另起一笔。"""
        notice = self.find_notice(payload.get("notice_no"))
        if notice is None:
            return {"ok": False, "message": f"整改通知不存在：{payload.get('notice_no')}"}
        agent = str(payload.get("agent") or "").strip()
        token = str(payload.get("token") or "").strip() or None
        receipts = self._receipts()

        if token:
            existing = self.find_receipt(token)
            if existing is not None and existing.get("通知编号") == notice["通知编号"]:
                return {
                    "ok": True,
                    "resumed": True,
                    "message": f"凭令牌重开原签收会话 {existing['回执编号']}（状态：{existing.get('状态')}），未新建回执",
                    "receipt": existing,
                }
        completed = next(
            (r for r in receipts if r.get("通知编号") == notice["通知编号"] and r.get("状态") == "已签收"),
            None,
        )
        if completed is not None:
            return {
                "ok": True,
                "completed": True,
                "message": f"{notice['通知编号']} 已签收完成（{completed['回执编号']}），直接返回原回执",
                "receipt": completed,
            }
        inflight = next(
            (r for r in receipts if r.get("通知编号") == notice["通知编号"] and r.get("状态") == "在途"),
            None,
        )
        if inflight is not None:
            return {
                "ok": True,
                "resumed": True,
                "message": f"该通知已有一笔在途签收 {inflight['回执编号']}（令牌 {inflight.get('幂等令牌')}），"
                "从任何设备重开都返回同一笔，不能再启动新整改",
                "receipt": inflight,
            }

        rid = max((r["id"] for r in receipts), default=0) + 1
        ts = now_text()
        token = token or f"SIGN-{notice['通知编号']}-{agent or 'AGENT'}-{datetime.now().strftime('%H%M%S')}-{rid}"
        receipt = {
            "id": rid,
            "回执编号": f"HZ-{notice['通知编号']}-{datetime.now().strftime('%Y%m%d')}-{rid:03d}",
            "通知编号": notice["通知编号"],
            "notice_id": notice.get("id"),
            "状态": "在途",
            "幂等令牌": token,
            "发起代理人": agent,
            "实际经办人": None,
            "实际经办步骤": None,
            "实际经办时间": None,
            "授权来源": payload.get("grant_no"),
            "授权快照": None,
            "设备标识": payload.get("device_id"),
            "设备名称": payload.get("device_name"),
            "渠道": payload.get("channel") or "电脑端",
            "纸单号": notice.get("纸单号"),
            "请求时间": ts,
            "创建时间": ts,
            "签收时间": None,
            "完成时间": None,
            "拒绝原因": None,
            "事件": [
                {
                    "时间": ts,
                    "动作": "发起签收",
                    "经办人": agent,
                    "设备": payload.get("device_id"),
                    "说明": "创建签收会话（在途）；提交时再做代理权限核验",
                }
            ],
        }
        receipts.append(receipt)
        self._persist(RECEIPT_KEY, receipts)
        return {"ok": True, "created": True, "message": f"已创建在途签收会话 {receipt['回执编号']}", "receipt": receipt}

    # ------------------------------------------------------------ 提交签收
    def _log_attempt(
        self,
        payload: dict[str, Any],
        notice: dict[str, Any],
        checks: list[dict[str, Any]],
        reason: str,
    ) -> None:
        attempts = self._attempts()
        attempts.append(
            {
                "id": max((a["id"] for a in attempts), default=0) + 1,
                "时间": now_text(),
                "通知编号": notice["通知编号"],
                "经办人": payload.get("agent"),
                "设备标识": payload.get("device_id"),
                "设备名称": payload.get("device_name"),
                "授权来源": payload.get("grant_no"),
                "渠道": payload.get("channel"),
                "受理结果": "拒绝受理",
                "原因": reason,
                "核验明细": checks,
            }
        )
        self._persist(ATTEMPT_KEY, attempts)

    @staticmethod
    def _add_event(receipt: dict[str, Any], action: str, actor: str, detail: str, device: Any = None) -> None:
        receipt.setdefault("事件", []).append(
            {"时间": now_text(), "动作": action, "经办人": actor, "设备": device, "说明": detail}
        )

    def submit_sign(self, payload: dict[str, Any]) -> dict[str, Any]:
        notice_no = str(payload.get("notice_no") or "").strip()
        agent = str(payload.get("agent") or "").strip()
        notice = self.find_notice(notice_no)
        if notice is None:
            return {"ok": False, "message": f"整改通知不存在：{notice_no or '（空编号）'}", "checks": []}
        if not agent:
            return {"ok": False, "message": "缺少签收经办人，无法核验签收代理", "checks": []}

        receipts = self._receipts()
        token = str(payload.get("token") or "").strip() or None
        # 必须在本次加载的 receipts 列表内定位令牌回执，
        # 否则 mutate 的是另一次读取产生的副本，持久化的仍是旧状态。
        token_receipt = next(
            (
                r
                for r in receipts
                if token and (r.get("回执编号") == token or r.get("幂等令牌") == token)
            ),
            None,
        )

        # 同令牌重放已完成回执：幂等返回原回执，不重复受理。
        if token_receipt is not None and token_receipt.get("状态") == "已签收":
            return {
                "ok": True,
                "idempotent": True,
                "message": (
                    f"该签收请求已完成：{token_receipt['回执编号']}（实际经办人 "
                    f"{token_receipt.get('实际经办人')}）。本次为重放/断线重查，返回原整改代办回执，"
                    "未重复启动整改"
                ),
                "receipt": token_receipt,
            }

        # 唯一经办人规则：通知已有有效回执时，除原回执幂等重放外一律拒绝。
        completed = next(
            (r for r in receipts if r.get("通知编号") == notice_no and r.get("状态") == "已签收"),
            None,
        )
        if completed is not None and not (
            token_receipt is not None and token_receipt.get("id") == completed.get("id")
        ):
            reason = (
                f"通知 {notice_no} 已有有效代办回执 {completed['回执编号']}"
                f"（经办人 {completed.get('实际经办人')}，授权来源 {completed.get('授权来源')}）。"
                "代办回执只允许由一位有效经办人完成；重复提交或从另一个设备重开不能再启动一笔整改，"
                "可凭回执编号或签收令牌重开查询结果"
            )
            checks = [self._check("unique_handler", "一张通知仅一位有效经办人", False, reason)]
            self._log_attempt(payload, notice, checks, reason)
            return {"ok": False, "duplicate": True, "message": f"拒绝受理：{reason}", "checks": checks, "receipt": completed}

        # 定位要补交完成的在途回执（显式令牌优先；否则同代理人的在途会话）。
        target: dict[str, Any] | None = None
        mode = "create"
        if token_receipt is not None and token_receipt.get("状态") == "在途":
            target = token_receipt
            mode = "complete"
        else:
            inflight = next(
                (
                    r
                    for r in receipts
                    if r.get("通知编号") == notice_no
                    and r.get("状态") == "在途"
                    and r.get("发起代理人") == agent
                ),
                None,
            )
            if inflight is not None:
                target = inflight
                mode = "complete"

        evaluation = self.evaluate(notice, agent, payload.get("grant_no"), completion=target)
        if not evaluation["ok"]:
            self._log_attempt(payload, notice, evaluation["checks"], evaluation["message"])
            if target is not None:
                self._add_event(
                    target,
                    "提交被拒绝",
                    agent,
                    f"代理核验未通过：{evaluation['message']}",
                    payload.get("device_id"),
                )
                self._persist(RECEIPT_KEY, receipts)
            return {
                "ok": False,
                "message": f"拒绝受理：{evaluation['message']}",
                "checks": evaluation["checks"],
                "chain": evaluation["chain"],
            }

        ts = now_text()
        grant = evaluation.get("grant")
        write_off = bool(payload.get("write_off_paper"))
        paper_no = str(payload.get("paper_no") or "").strip() or notice.get("纸单号")
        handled_at = str(payload.get("handled_at") or "").strip()

        if mode == "complete" and target is not None:
            receipt = target
            receipt["状态"] = "已签收"
            receipt["实际经办人"] = agent
            if payload.get("actual_step"):
                receipt["实际经办步骤"] = str(payload["actual_step"]).strip()
            if handled_at:
                receipt["实际经办时间"] = handled_at
            receipt["签收时间"] = ts
            receipt["完成时间"] = ts
            receipt["渠道"] = payload.get("channel") or receipt.get("渠道") or "纸单补交"
            if payload.get("device_id"):
                receipt["设备标识"] = payload["device_id"]
            if payload.get("device_name"):
                receipt["设备名称"] = payload["device_name"]
            if payload.get("grant_no"):
                receipt["授权来源"] = str(payload["grant_no"]).strip()
            if grant is not None:
                receipt["授权快照"] = {
                    "委托编号": grant["委托编号"],
                    "委托人": grant["委托人"],
                    "代理人": grant["代理人"],
                    "授权区域": grant["授权区域"],
                    "授权证照编号": grant["授权证照编号"],
                }
            if paper_no:
                receipt["纸单号"] = paper_no
            receipt["拒绝原因"] = None
            self._add_event(
                receipt,
                "签收完成",
                agent,
                f"代理核验通过（{evaluation['chain']}）；实际经办步骤：{receipt.get('实际经办步骤')}；"
                f"授权来源：{receipt.get('授权来源')}；纸单 {receipt.get('纸单号') or '—'}，"
                f"实际经办时间 {receipt.get('实际经办时间')}",
                payload.get("device_id"),
            )
            if write_off and receipt.get("纸单号"):
                self._add_event(
                    receipt,
                    "纸单核销",
                    agent,
                    f"纸单 {receipt['纸单号']} 与回执通知号/经办时间核对一致，核销完成",
                    payload.get("device_id"),
                )
        else:
            next_id = max((r["id"] for r in receipts), default=0) + 1
            seq = sum(1 for r in receipts if r.get("通知编号") == notice_no) + 1
            receipt_no = f"HZ-{notice_no}-{datetime.now().strftime('%Y%m%d')}-{seq:03d}"
            receipt_token = token or f"SIGN-{notice_no}-{agent}-{datetime.now().strftime('%H%M%S')}-{next_id}"
            is_self = evaluation["chain"] == "holder_self"
            receipt = {
                "id": next_id,
                "回执编号": receipt_no,
                "通知编号": notice_no,
                "notice_id": notice.get("id"),
                "状态": "已签收",
                "幂等令牌": receipt_token,
                "发起代理人": agent,
                "实际经办人": agent,
                "实际经办步骤": str(
                    payload.get("actual_step")
                    or ("以现行证照持有人本人身份签收整改通知" if is_self else "代办签收整改通知并确认整改事项")
                ).strip(),
                "实际经办时间": handled_at or ts,
                "授权来源": payload.get("grant_no") or ("证照持有人本人（无需委托）" if is_self else None),
                "授权快照": (
                    {
                        "委托编号": grant["委托编号"],
                        "委托人": grant["委托人"],
                        "代理人": grant["代理人"],
                        "授权区域": grant["授权区域"],
                        "授权证照编号": grant["授权证照编号"],
                    }
                    if grant is not None
                    else {"方式": "现行持有人本人签收", "持有人": agent}
                ),
                "设备标识": payload.get("device_id"),
                "设备名称": payload.get("device_name"),
                "渠道": payload.get("channel") or ("持有人本人办理" if is_self else "电脑端"),
                "纸单号": paper_no,
                "请求时间": ts,
                "创建时间": ts,
                "签收时间": ts,
                "完成时间": ts,
                "拒绝原因": None,
                "事件": [
                    {"时间": ts, "动作": "发起签收", "经办人": agent, "设备": payload.get("device_id"), "说明": "提交签收请求"},
                    {
                        "时间": ts,
                        "动作": "签收完成",
                        "经办人": agent,
                        "设备": payload.get("device_id"),
                        "说明": f"代理核验通过（{evaluation['chain']}）；授权来源：{payload.get('grant_no') or '持有人本人'}",
                    },
                ],
            }
            if write_off and paper_no:
                receipt["事件"].append(
                    {
                        "时间": ts,
                        "动作": "纸单核销",
                        "经办人": agent,
                        "设备": payload.get("device_id"),
                        "说明": f"纸单 {paper_no} 与回执核对一致，核销完成",
                    }
                )
            receipts.append(receipt)

        self._persist(RECEIPT_KEY, receipts)

        # 回写整改通知的签收/纸单状态（通知台账是整改模块侧的事实）。
        notices = self._notices()
        notice_row = next(x for x in notices if x["通知编号"] == notice_no)
        notice_row["签收状态"] = "已签收"
        notice_row["签收回执编号"] = receipt["回执编号"]
        if handled_at and not notice_row.get("纸单经办时间"):
            notice_row["纸单经办时间"] = handled_at
        if paper_no and not notice_row.get("纸单号"):
            notice_row["纸单号"] = paper_no
        if write_off and notice_row.get("纸单号") and notice_row.get("纸单核销状态") != "已核销":
            notice_row["纸单核销状态"] = "已核销"
            notice_row["纸单核销人"] = agent
            notice_row["纸单核销时间"] = ts
        self._persist(NOTICE_KEY, notices)

        return {
            "ok": True,
            "message": (
                f"整改代办回执 {receipt['回执编号']} 已生效：实际经办人 {agent}；"
                f"授权来源 {receipt.get('授权来源') or '—'}；实际经办时间 {receipt['实际经办时间']}。"
                "历史签字与授权来源已归档，后续转交/换发不得替换经办人"
            ),
            "receipt": receipt,
            "notice": self.notice_view(notice_row),
            "checks": evaluation["checks"],
        }

    # ------------------------------------------------------------ 纸单核销
    def write_off_paper(self, payload: dict[str, Any]) -> dict[str, Any]:
        notice = self.find_notice(payload.get("notice_no"))
        if notice is None:
            return {"ok": False, "message": f"整改通知不存在：{payload.get('notice_no')}"}
        operator = str(payload.get("operator") or "").strip()
        receipts = self._receipts()
        receipt = next(
            (r for r in receipts if r.get("通知编号") == notice["通知编号"] and r.get("状态") == "已签收"),
            None,
        )
        if receipt is None:
            return {"ok": False, "message": f"{notice['通知编号']} 尚无有效签收回执，不能核销纸单（请先完成代办签收）"}
        if not notice.get("纸单号"):
            return {"ok": False, "message": f"{notice['通知编号']} 没有纸质送达单，无需核销"}
        notices = self._notices()
        row = next(x for x in notices if x["通知编号"] == notice["通知编号"])
        ts = now_text()
        row["纸单核销状态"] = "已核销"
        row["纸单核销人"] = operator or receipt.get("实际经办人")
        row["纸单核销时间"] = ts
        self._persist(NOTICE_KEY, notices)
        self._add_event(
            receipt,
            "纸单核销",
            row["纸单核销人"],
            f"纸单 {row['纸单号']}（通知号 {notice['通知编号']}，实际经办时间 {notice.get('纸单经办时间')}）"
            "与代办回执核对一致，核销完成",
        )
        self._persist(RECEIPT_KEY, receipts)
        return {
            "ok": True,
            "message": f"{notice['通知编号']} 纸单 {row['纸单号']} 已由 {row['纸单核销人']} 核销",
            "notice": self.notice_view(row),
        }

    # ------------------------------------------------------------ 证照转交/接管
    def register_transfer(self, payload: dict[str, Any]) -> dict[str, Any]:
        cert_no = str(payload.get("cert_no") or "").strip()
        from_holder = str(payload.get("from_holder") or "").strip()
        to_holder = str(payload.get("to_holder") or "").strip()
        operator = str(payload.get("operator") or "证照管理员").strip()
        if not cert_no or not from_holder or not to_holder:
            return {"ok": False, "message": "转交登记缺少证照编号、原持有人或新持有人"}
        certs = store.rows("certificate")
        cert = next((c for c in certs if c.get("证照编号") == cert_no), None)
        if cert is None:
            return {"ok": False, "message": f"证照模块中不存在证照：{cert_no}"}
        if cert.get("持有人") != from_holder:
            return {
                "ok": False,
                "message": f"转交登记被拒绝：{cert_no} 当前持有人为 {cert.get('持有人')}，与登记的原持有人 {from_holder} 不一致",
            }

        transfers = self._transfers()
        tid = max((t["id"] for t in transfers), default=0) + 1
        tno = f"ZZ-CERT-{datetime.now().strftime('%Y%m%d')}-{tid:02d}"
        ts = now_text()
        effective_at = str(payload.get("effective_at") or ts).strip()
        linked = [n for n in self._notices() if n.get("证照编号") == cert_no]
        summary = [
            {
                "通知编号": n["通知编号"],
                "回执编号": n.get("签收回执编号") if n.get("签收状态") == "已签收" else None,
                "状态": n.get("签收状态"),
            }
            for n in linked
        ]
        transfer = {
            "id": tid,
            "转交编号": tno,
            "证照编号": cert_no,
            "证照名称": cert.get("证照名称"),
            "原持有人": from_holder,
            "新持有人": to_holder,
            "登记人": operator,
            "登记时间": ts,
            "生效时间": effective_at,
            "状态": "已生效",
            "接管状态": "待接管",
            "接管人": None,
            "接管时间": None,
            "登记说明": str(payload.get("note") or "证照管理员登记转交；登记时跨模块读取整改代办回执"),
            "登记时回执摘要": summary,
            "接管事实": None,
        }
        transfers.append(transfer)
        self._persist(TRANSFER_KEY, transfers)

        # 证照模块同步当前持有人与沿革；历史回执的经办人不受影响。
        cert["持有人"] = to_holder
        cert.setdefault("持有人沿革", []).append(
            {"持有人": to_holder, "起始": effective_at, "依据": f"证照转交 {tno}（{operator} 登记）"}
        )
        cert["备注"] = f"{datetime.now().strftime('%Y-%m-%d')} 经转交单 {tno} 由 {from_holder} 转交 {to_holder} 并生效"
        self._persist("certificate", certs)
        return {"ok": True, "message": f"证照 {cert_no} 转交已登记并生效：{from_holder} → {to_holder}（{tno}）", "transfer": transfer}

    @staticmethod
    def _receipt_fact(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "通知编号": r.get("通知编号"),
            "回执编号": r.get("回执编号"),
            "实际经办人": r.get("实际经办人"),
            "授权来源": r.get("授权来源"),
            "实际经办步骤": r.get("实际经办步骤"),
            "实际经办时间": r.get("实际经办时间"),
            "签收时间": r.get("签收时间"),
            "设备名称": r.get("设备名称"),
        }

    def takeover(self, transfer_id: int | str, operator: str | None = None) -> dict[str, Any]:
        transfers = self._transfers()
        try:
            tid = int(transfer_id)
        except (TypeError, ValueError):
            return {"ok": False, "message": f"转交单编号无效：{transfer_id}"}
        transfer = next((t for t in transfers if t.get("id") == tid), None)
        if transfer is None:
            return {"ok": False, "message": f"转交单不存在：{transfer_id}"}
        actor = (operator or "").strip() or transfer.get("新持有人")
        if operator and actor != transfer.get("新持有人"):
            return {
                "ok": False,
                "message": f"接管被拒绝：{actor} 不是转交单 {transfer['转交编号']} 的新持有人 {transfer.get('新持有人')}",
            }

        cert_no = transfer["证照编号"]
        notices = [n for n in self._notices() if n.get("证照编号") == cert_no]
        notice_nos = {n["通知编号"] for n in notices}
        receipts = [r for r in self._receipts() if r.get("通知编号") in notice_nos]
        signed = [r for r in receipts if r.get("状态") == "已签收"]
        inflight = [r for r in receipts if r.get("状态") == "在途"]
        paper_pending = [
            {"通知编号": n["通知编号"], "纸单号": n.get("纸单号"), "纸单接收人": n.get("纸单接收人")}
            for n in notices
            if n.get("纸单核销状态") == "待核销"
        ]
        unsigned = [n["通知编号"] for n in notices if n.get("签收状态") != "已签收"]

        ts = now_text()
        facts = {
            "接管时间": ts,
            "接管人": actor,
            "已签收回执": [self._receipt_fact(r) for r in signed],
            "在途回执": [
                {"通知编号": r.get("通知编号"), "回执编号": r.get("回执编号"), "状态": "在途"}
                for r in inflight
            ],
            "未签收通知": unsigned,
            "待核销纸单": paper_pending,
            "后续整改依据": [
                (
                    f"{r.get('通知编号')}：代理人 {r.get('实际经办人')} 依据授权 "
                    f"{r.get('授权来源')}（范围匹配）于 {r.get('实际经办时间')} 实际经办"
                    f"「{r.get('实际经办步骤')}」，回执 {r.get('回执编号')} 已生效"
                )
                for r in signed
            ],
        }
        transfer["接管状态"] = "已接管"
        transfer["接管人"] = actor
        transfer["接管时间"] = ts
        transfer["接管事实"] = facts
        self._persist(TRANSFER_KEY, transfers)

        # 丙凭每一份有效代办回执事实创建后续整改任务（同一通知不重复建）。
        followups = self._followups()
        existing_nos = {f.get("通知编号") for f in followups}
        created: list[dict[str, Any]] = []
        for r in signed:
            if r.get("通知编号") in existing_nos:
                continue
            notice = next(n for n in notices if n["通知编号"] == r["通知编号"])
            fid = max((f["id"] for f in followups), default=0) + 1
            task = {
                "id": fid,
                "任务编号": f"ZG-RECT-{r['通知编号']}-{fid:03d}",
                "通知编号": r["通知编号"],
                "整改事项": notice.get("整改事项"),
                "整改要求": notice.get("整改要求"),
                "整改期限": notice.get("整改期限"),
                "责任范围": notice.get("责任范围"),
                "责任人": actor,
                "状态": "待启动",
                "依据类型": "整改代办回执",
                "依据回执编号": r["回执编号"],
                "授权来源": r.get("授权来源"),
                "依据事实": (
                    f"代理人 {r.get('实际经办人')} 依据证照持有人授权（{r.get('授权来源')}，"
                    f"范围 {notice.get('责任范围')} 与检查部门确认范围一致）于 {r.get('实际经办时间')} "
                    f"实际经办：{r.get('实际经办步骤')}；回执 {r['回执编号']} 于 {r.get('签收时间')} 签收生效"
                ),
                "来源转交编号": transfer["转交编号"],
                "创建时间": ts,
                "启动时间": None,
            }
            followups.append(task)
            created.append(task)
        self._persist(FOLLOWUP_KEY, followups)

        if signed:
            basis = "、".join(r["回执编号"] for r in signed)
        else:
            basis = "暂无有效代办回执"
        paper_msg = (
            f"乙仍需核销 {len(paper_pending)} 张纸单（"
            + "、".join(p["通知编号"] + "/" + str(p["纸单号"]) for p in paper_pending)
            + "）"
            if paper_pending
            else "乙名下纸单均已核销，无待核销纸单"
        )
        message = (
            f"{actor} 已在证照工作台接管 {transfer['转交编号']}：证照管理读取整改代办回执，"
            f"确认有效回执 {len(signed)} 份（{basis}）、在途 {len(inflight)} 笔、未签收 {len(unsigned)} 份；"
            f"{paper_msg}；丙凭上述回执事实启动后续整改"
        )
        return {
            "ok": True,
            "message": message,
            "transfer": transfer,
            "facts": facts,
            "followups": self._followups(),
            "created": created,
        }

    def start_followup(self, task_id: int | str, operator: str | None = None) -> dict[str, Any]:
        followups = self._followups()
        try:
            fid = int(task_id)
        except (TypeError, ValueError):
            return {"ok": False, "message": f"整改任务编号无效：{task_id}"}
        task = next((f for f in followups if f.get("id") == fid), None)
        if task is None:
            return {"ok": False, "message": f"后续整改任务不存在：{task_id}"}
        task["状态"] = "整改中"
        task["启动时间"] = now_text()
        if operator:
            task["启动人"] = operator
        self._persist(FOLLOWUP_KEY, followups)
        return {"ok": True, "message": f"整改任务 {task['任务编号']} 已由 {operator or task.get('责任人')} 启动", "task": task}

    # ------------------------------------------------------------ 看板/重置
    def _guidance(self, notices: list[dict[str, Any]], receipts: list[dict[str, Any]], transfers: list[dict[str, Any]]) -> dict[str, Any]:
        a19 = next((n for n in notices if n["通知编号"] == "A19"), None)
        a20 = next((n for n in notices if n["通知编号"] == "A20"), None)
        t1 = next((t for t in transfers if t.get("转交编号") == scenario.TRANSFER_NO), None)
        a19_receipt = next((r for r in receipts if r.get("通知编号") == "A19"), None)
        a19_signed = a19_receipt is not None and a19_receipt.get("状态") == "已签收"
        takeover_done = t1 is not None and t1.get("接管状态") == "已接管"

        if not a19_signed:
            headline = (
                "当前处于「乙的 A19 签收在途 + 甲→丙转交已生效」状态："
                "乙仍可凭原令牌和纸单事实按 A19 原通知完成签收（走原授权快照链）；"
                "丙已成为北区证照现行持有人，可在证照工作台办理接管并确认后续整改；"
                "A20 仅有乙电脑打开记录，未签收，乙不能用甲的南区委托签北区通知。"
            )
        else:
            headline = (
                f"A19 已由乙完成代办签收（回执 {a19_receipt.get('回执编号')}，"
                f"授权来源 {a19_receipt.get('授权来源')}），历史经办人固定为乙；"
                "转交与证照换发不替换该签字。丙凭该回执事实接管并推进 A19 后续整改；"
                "A20 在交接后应由现行持有人丙本人签收（或凭丙新出具的匹配北区范围的授权）。"
            )
        return {
            "headline": headline,
            "who_can_sign_original_notice": [
                {
                    "notice": "A19",
                    "who": "乙（原授权代理人）",
                    "basis": f"在途回执 {scenario.A19_RECEIPT_NO} 令牌 {scenario.A19_TOKEN}、"
                    f"北区委托 {scenario.GRANT_NORTH}、纸单 {scenario.A19_PAPER_NO} 实际经办 {scenario.A19_HANDLED_AT}",
                    "state": "可补交完成" if not a19_signed else "已完成（幂等重查）",
                },
                {
                    "notice": "A20",
                    "who": "丙（现行证照持有人）本人；或丙重新授权且范围含北区的代理人",
                    "basis": "A20 仅在乙电脑打开（DEV-YI-PC-01，2026-12-04 16:05），无回执、无纸单；"
                    f"甲的南区委托 {scenario.GRANT_SOUTH} 范围不含北区，且转交生效后委托人已不是现行持有人",
                    "state": "待有效签收",
                },
            ],
            "who_confirms_followup": {
                "who": "丙",
                "basis": f"转交单 {scenario.TRANSFER_NO}（证照管理员·许岚 {scenario.TRANSFER_REGISTERED_AT} 登记，"
                f"{scenario.TRANSFER_EFFECTIVE_AT} 生效）；丙在证照工作台办理接管后，"
                "读取整改代办回执并据此创建/确认后续整改任务",
                "state": "已接管" if takeover_done else "待丙办理接管",
            },
            "invariants": [
                "代理范围必须同时匹配检查部门确认的责任范围与证照持有人，二者缺一即拒绝受理。",
                "甲的南区委托 WT-JIA-YI-NAN-2025 不能用于乙在北区收到的 A19/A20 整改通知。",
                "一张整改通知只允许一位有效经办人完成；重复提交或从另一设备重开不会再启动一笔整改。",
                "原经办可凭回执编号/签收令牌在断线后重开查询，返回同一笔回执。",
                "交接后归属调整不改写历史签字；证照换发不能把历史经办人乙换成新持有人丙。",
                "仅打开签收页面（含 A20 在乙电脑打开）不构成签收。",
            ],
        }

    def board(self) -> dict[str, Any]:
        notices = self._notices()
        receipts = self._receipts()
        transfers = self._transfers()
        scenario_certs = {scenario.CERT_NORTH, scenario.CERT_SOUTH}
        return {
            "ok": True,
            "server_time": now_text(),
            "scenario": {
                "persons": {"原责任人/原持有人": "甲", "代办代理人": "乙", "新持有人": "丙", "证照管理员": "证照管理员·许岚"},
                "notices": ["A19", "A20"],
                "tokens": {"A19": scenario.A19_TOKEN, "receipt": scenario.A19_RECEIPT_NO},
            },
            "notices": [self.notice_view(n) for n in notices],
            "grants": self._grants(),
            "receipts": receipts,
            "opens": self._opens(),
            "attempts": self._attempts(),
            "transfers": transfers,
            "followups": self._followups(),
            "certificates": [
                c for c in store.rows("certificate") if c.get("证照编号") in scenario_certs
            ],
            "guidance": self._guidance(notices, receipts, transfers),
        }

    def reset_scenario(self) -> dict[str, Any]:
        fresh = scenario.fresh_scenario()
        for key, rows in fresh.items():
            self._persist(key, rows)
        certs = store.rows("certificate")
        cert_kept = [
            c
            for c in certs
            if c.get("id") not in (6, 7) and c.get("证照编号") not in (scenario.CERT_NORTH, scenario.CERT_SOUTH)
        ]
        cert_kept.extend(scenario.certificate_scenario_rows())
        self._persist("certificate", cert_kept)
        audits = store.rows("audit_check")
        audit_kept = [
            a
            for a in audits
            if a.get("id") not in (6, 7) and a.get("通知编号") not in ("A19", "A20")
        ]
        audit_kept.extend(scenario.audit_check_scenario_rows())
        self._persist("audit_check", audit_kept)
        return self.board()


agent_sign_service = AgentSignService()

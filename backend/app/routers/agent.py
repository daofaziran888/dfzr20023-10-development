"""整改代办签收核验 API：代理核验、代办回执、纸单核销、证照转交接管。

路由前缀 /api/agent；在 routers 汇总中先于通用资源路由注册，
避免 /api/agent/{key} 被 /api/{module}/{entry_id:int} 动态路由抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.agent_sign import agent_sign_service as svc

router = APIRouter(prefix="/api/agent", tags=["整改代办签收"])


class OpenPayload(BaseModel):
    notice_no: str
    agent: str
    device_id: str | None = None
    device_name: str | None = None
    note: str | None = None


class PreparePayload(BaseModel):
    notice_no: str
    agent: str
    device_id: str | None = None
    device_name: str | None = None
    token: str | None = None
    grant_no: str | None = None
    channel: str | None = None


class SignSubmitPayload(BaseModel):
    notice_no: str
    agent: str
    device_id: str | None = None
    device_name: str | None = None
    token: str | None = None
    grant_no: str | None = None
    channel: str | None = "电脑端"
    actual_step: str | None = None
    handled_at: str | None = Field(default=None, description="纸单上的实际经办时间")
    paper_no: str | None = None
    write_off_paper: bool = False
    note: str | None = None


class PaperWriteOffPayload(BaseModel):
    notice_no: str
    operator: str | None = None
    receipt_no: str | None = None


class TransferRegisterPayload(BaseModel):
    cert_no: str
    from_holder: str
    to_holder: str
    operator: str | None = "证照管理员"
    effective_at: str | None = None
    note: str | None = None


class TakeoverPayload(BaseModel):
    operator: str | None = None


class FollowupStartPayload(BaseModel):
    operator: str | None = None


@router.get("/scenario")
def scenario_board() -> dict[str, Any]:
    """演练全景：通知、授权、回执、打开记录、拒绝记录、转交、后续整改与核验说明。"""
    return svc.board()


@router.get("/notices/{notice_no}")
def notice_detail(notice_no: str) -> dict[str, Any]:
    view = svc.get_notice_detail(notice_no)
    if view is None:
        return {"ok": False, "message": f"整改通知不存在：{notice_no}"}
    return {"ok": True, "notice": view}


@router.get("/authority")
def authority_preview(notice_no: str, agent: str, grant_no: str | None = None) -> dict[str, Any]:
    """只核验不落库：查看某代理人/授权对某通知是否有权签收。"""
    return svc.authority_preview(notice_no, agent, grant_no)


@router.get("/receipts/{key}")
def receipt_lookup(key: str) -> dict[str, Any]:
    """原经办断线后凭回执编号或签收令牌重开查结果。"""
    return svc.get_receipt(key)


@router.post("/open")
def record_open(payload: OpenPayload) -> dict[str, Any]:
    """记录签收页打开行为；打开不等于签收（A20 仅在乙电脑打开）。"""
    return svc.record_open(payload.model_dump())


@router.post("/prepare")
def prepare_sign(payload: PreparePayload) -> dict[str, Any]:
    """发起或幂等重开签收会话，返回在途回执（不做最终受理）。"""
    return svc.prepare_sign(payload.model_dump())


@router.post("/sign/submit")
def submit_sign(payload: SignSubmitPayload) -> dict[str, Any]:
    """核验签收代理并产出整改代办回执；含纸单补交、重复/越权拦截。"""
    return svc.submit_sign(payload.model_dump())


@router.post("/paper/write-off")
def write_off_paper(payload: PaperWriteOffPayload) -> dict[str, Any]:
    """纸质整改单与电子回执核对一致后核销。"""
    return svc.write_off_paper(payload.model_dump())


@router.post("/transfer/register")
def register_transfer(payload: TransferRegisterPayload) -> dict[str, Any]:
    """证照管理员登记持有人转交（跨模块读取整改回执摘要并同步证照持有人）。"""
    return svc.register_transfer(payload.model_dump())


@router.post("/transfer/{transfer_id}/takeover")
def takeover(transfer_id: int, payload: TakeoverPayload | None = None) -> dict[str, Any]:
    """新持有人在证照工作台办理接管：读取整改代办回执，生成后续整改依据与任务。"""
    return svc.takeover(transfer_id, payload.operator if payload else None)


@router.post("/followup/{task_id}/start")
def start_followup(task_id: int, payload: FollowupStartPayload | None = None) -> dict[str, Any]:
    """新持有人凭回执事实启动后续整改任务。"""
    return svc.start_followup(task_id, payload.operator if payload else None)


@router.post("/reset")
def reset_scenario() -> dict[str, Any]:
    """把甲乙丙/A19/A20 演练场景恢复到脚本初始状态（供反复演练与验收）。"""
    return svc.reset_scenario()

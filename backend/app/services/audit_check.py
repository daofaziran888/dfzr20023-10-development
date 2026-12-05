"""合规检查领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class AuditCheckService(BaseModuleService):
    MODULE = "audit_check"
    ENTITY = "检查记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["检查日期", "检查部门", "检查内容", "检查结论", "整改通知", "整改期限", "责任人", "通知编号", "责任范围", "关联证照编号"]
    REQUIRED_FIELDS = ["检查日期", "检查部门", "检查内容"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交检查记录": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

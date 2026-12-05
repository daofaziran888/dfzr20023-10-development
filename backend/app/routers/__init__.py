"""业务路由汇总：所有模块共用一套资源路由，外加跨模块API路由。"""
from __future__ import annotations

from app.routers import agent
from app.routers import resource
from app.routers import cross_module

# agent 路由含 /api/agent/<固定动作> 与 /api/agent/{key} 风格路径，
# 必须先于通用资源路由注册，避免 /api/agent/scenario 被 /api/{module}/{entry_id:int} 抢占。
ROUTERS = [agent, resource, cross_module]

# Export resource router for backward compatibility
router = resource.router

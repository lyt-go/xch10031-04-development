"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, dashboard, dispatch

# 调度专用固定路径必须先于通用 /api/{module}/{entry_id} 注册。
ROUTERS = [dashboard, dispatch, resource]

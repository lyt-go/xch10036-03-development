"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, cross_ref, retest

# 资源路由的 /api/{module} 会吃掉任意前缀，固定前缀的专用路由必须排在它前面。
ROUTERS = [retest, resource, cross_ref]

"""业务路由汇总：专用路由先注册，避免被通用资源路由的动态路径截胡。"""
from __future__ import annotations

from app.routers import resource, timecode_import

# timecode_import 含固定前缀 /api/timecode-import，必须排在 /api/{module} 之前，
# 否则 GET /timecode-import/claim 会被通用路由当成 {module}/{entry_id} 匹配。
ROUTERS = [timecode_import, resource]

"""Domain HTTP routers mounted by the ASGI application."""

from service.router import Router
from service.routes.conversion import router as conversion_router
from service.routes.health import router as health_router
from service.routes.session import router as session_router
from service.routes.ui import router as ui_router
from service.routes.v1 import router as v1_router

ui_api_router = Router(prefix="/ui/api")
ui_api_router.include_router(session_router)
ui_api_router.include_router(conversion_router)

# Mirror under /api/* so both uiPath="/ui" and uiPath="/" work without 404
root_api_router = Router(prefix="/api")
root_api_router.include_router(session_router)
root_api_router.include_router(conversion_router)

__all__ = [
    "conversion_router",
    "health_router",
    "root_api_router",
    "session_router",
    "ui_api_router",
    "ui_router",
    "v1_router",
]

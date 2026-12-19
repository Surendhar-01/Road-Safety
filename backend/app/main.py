import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.ai import router as ai_router
from app.api.routes.admin_authorities import router as admin_authorities_router
from app.api.routes.analytics import router as analytics_router
from app.api.routes.auth import router as auth_router
from app.api.routes.complaints import router as complaints_router
from app.api.routes.citizens import router as citizens_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes.evidence_requests import router as evidence_requests_router
from app.api.routes.health import router as health_router
from app.api.routes.investigations import router as investigations_router
from app.api.routes.notifications import router as notifications_router
from app.api.routes.recommendations import router as recommendations_router
from app.api.routes.risks import router as risks_router
from app.api.routes.roles import router as roles_router
from app.core.config import get_settings
from app.core.logging import configure_logging

configure_logging()
logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Recover AI jobs left in "processing" after an unclean shutdown and
    # reschedule any pending jobs. Startup must not fail if the DB is offline.
    try:
        from app.services.ai_processing import recover_stale_jobs, resume_pending_jobs

        await recover_stale_jobs()
        await resume_pending_jobs()
    except Exception:
        logger.exception("AI startup recovery failed")
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.api_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(Exception)
async def centralized_error_handler(request: Request, exc: Exception):
    logger.exception(
        "Unhandled error while processing %s %s", request.method, request.url.path
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred."},
    )


app.include_router(health_router)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(ai_router)
api_router.include_router(admin_authorities_router)
api_router.include_router(analytics_router)
api_router.include_router(complaints_router)
api_router.include_router(citizens_router)
api_router.include_router(dashboard_router)
api_router.include_router(evidence_requests_router)
api_router.include_router(investigations_router)
api_router.include_router(notifications_router)
api_router.include_router(risks_router)
api_router.include_router(recommendations_router)
api_router.include_router(auth_router)
api_router.include_router(roles_router)
app.include_router(api_router)

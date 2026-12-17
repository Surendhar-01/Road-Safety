from fastapi import APIRouter
from app.core.config import get_settings
from app.database.supabase import (
    SupabaseConfigurationError,
    get_supabase_client,
)

router = APIRouter()


@router.get("/health")
async def health():
    settings = get_settings()
    supabase_status = "not_configured"
    try:
        get_supabase_client()
        supabase_status = "configured"
    except SupabaseConfigurationError:
        pass

    return {
        "status": "ok",
        "application": settings.app_name,
        "api_version": settings.api_version,
        "supabase": supabase_status,
    }

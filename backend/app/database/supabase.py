import logging
from functools import lru_cache
from supabase import Client, create_client

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class SupabaseConfigurationError(RuntimeError):
    pass


@lru_cache
def get_supabase_client() -> Client:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise SupabaseConfigurationError(
            "Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY."
        )

    try:
        return create_client(settings.supabase_url, settings.supabase_anon_key)
    except Exception as exc:
        logger.error("Failed to initialize the Supabase client")
        raise SupabaseConfigurationError("Could not initialize Supabase") from exc


@lru_cache
def get_supabase_service_client() -> Client:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise SupabaseConfigurationError(
            "Server-only Supabase configuration is incomplete."
        )

    try:
        return create_client(
            settings.supabase_url,
            settings.supabase_service_role_key,
        )
    except Exception as exc:
        logger.error("Failed to initialize the Supabase service client")
        raise SupabaseConfigurationError(
            "Could not initialize the server-only Supabase client"
        ) from exc

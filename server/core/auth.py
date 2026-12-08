"""
API Key Authentication Middleware

Protected API requests must include the X-API-Key header matching
API_SECRET_KEY. Public mobile app read endpoints stay available without a
client-shipped secret.

If API_SECRET_KEY is not set, protected requests are rejected (fail closed)
unless ALLOW_INSECURE_DEV=true is set for local development.
"""

import hmac

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from core.config import settings

# Paths that don't require authentication for every method.
PUBLIC_PATHS = {
    "/",
    "/health",
    "/openapi.json",
    "/api/admin/login",
}

PUBLIC_PREFIXES = (
    "/docs",
    "/redoc",
    "/dashboard",
    "/count",
    "/static",
)

# Read endpoints needed by the public mobile app.
PUBLIC_GET_PATHS = {
    "/api/environment",
    "/api/system-info",
    "/api/buses",
    "/api/routes",
    "/api/stops",
    "/api/bus-route-mapping",
    "/api/passengers/latest",
    "/api/pm_zones",
    "/api/developer-settings",
}

PUBLIC_GET_PREFIXES = (
    "/api/analytics/",
    "/api/route-file/",
    "/api/pm_zones/",
)

# User-initiated public app actions. These must validate/rate-limit at the
# route level because a mobile app secret cannot be kept private.
PUBLIC_METHOD_PATHS = {
    ("POST", "/api/feedback"),
    ("POST", "/api/rides/start"),
    ("POST", "/api/rides/end"),
    ("POST", "/api/rides/status"),
    ("POST", "/api/ring"),
}


def _is_public_request(method: str, path: str) -> bool:
    if method == "OPTIONS":
        return True

    method = "GET" if method == "HEAD" else method

    if path in PUBLIC_PATHS or any(path.startswith(prefix) for prefix in PUBLIC_PREFIXES):
        return True

    if method == "GET":
        return path in PUBLIC_GET_PATHS or any(
            path.startswith(prefix) for prefix in PUBLIC_GET_PREFIXES
        )

    return (method, path) in PUBLIC_METHOD_PATHS


class APIKeyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Allow explicit public app/review paths without auth.
        path = request.url.path
        if _is_public_request(request.method, path):
            return await call_next(request)

        if not settings.API_SECRET_KEY:
            # Fail closed: only skip auth when explicitly allowed for local dev.
            if settings.ALLOW_INSECURE_DEV:
                return await call_next(request)
            return JSONResponse(
                status_code=503,
                content={"detail": "Server misconfigured: API_SECRET_KEY is not set."}
            )

        # Header only: query-string keys leak into logs and browser history.
        api_key = request.headers.get("X-API-Key")

        if not api_key:
            return JSONResponse(
                status_code=401,
                content={"detail": "Missing API key. Include X-API-Key header."}
            )
        
        if not hmac.compare_digest(api_key.encode(), settings.API_SECRET_KEY.encode()):
            return JSONResponse(
                status_code=403,
                content={"detail": "Invalid API key"}
            )
        
        return await call_next(request)

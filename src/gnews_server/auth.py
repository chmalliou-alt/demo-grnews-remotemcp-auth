import json
import logging

import jwt
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from gnews_server.config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# AuthKit publishes its signing keys here; PyJWKClient caches them between requests.
jwks_client = jwt.PyJWKClient(f"{settings.WORKOS_AUTHKIT_DOMAIN}/oauth2/jwks", cache_keys=True)


def verify_token(token: str) -> dict:
    """Verify an AuthKit access token: signature, issuer, audience and expiry."""
    signing_key = jwks_client.get_signing_key_from_jwt(token)
    payload = jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        issuer=settings.WORKOS_AUTHKIT_DOMAIN,
        audience=settings.MCP_RESOURCE_URL,
        options={"require": ["exp", "iss", "aud", "sub"]},
    )
    # Agent tokens are signed by the same issuer; WorkOS recommends rejecting them.
    if payload.get("sub_profile") == "ai_agent":
        raise jwt.InvalidTokenError("Agent tokens are not accepted")
    return payload


def _error_response(status_code: int, error: str, description: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": error, "error_description": description},
        headers={
            "WWW-Authenticate": (
                f'Bearer error="{error}", error_description="{description}", '
                f'resource_metadata="{settings.RESOURCE_METADATA_URL}"'
            )
        },
    )


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/.well-known/") or request.method == "OPTIONS":
            return await call_next(request)

        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return _error_response(401, "invalid_token", "Missing or invalid authorization header")
        token = auth_header.removeprefix("Bearer ").strip()

        try:
            payload = await run_in_threadpool(verify_token, token)
        except jwt.PyJWTError as e:
            logger.info("Token validation failed: %s", e)
            return _error_response(401, "invalid_token", "Token validation failed")

        # Tool calls need the configured scope (e.g. gnews:read).
        if settings.REQUIRED_SCOPE:
            try:
                request_data = json.loads(await request.body())
            except (json.JSONDecodeError, UnicodeDecodeError):
                request_data = {}
            is_tool_call = isinstance(request_data, dict) and request_data.get("method") == "tools/call"
            granted = set(payload.get("scope", "").split())
            if is_tool_call and settings.REQUIRED_SCOPE not in granted:
                return _error_response(403, "insufficient_scope", f"Scope {settings.REQUIRED_SCOPE} required")

        request.state.user_id = payload["sub"]
        request.state.org_id = payload.get("org_id")
        return await call_next(request)

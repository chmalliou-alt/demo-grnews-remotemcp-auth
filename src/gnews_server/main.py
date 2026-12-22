import contextlib

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from gnews_server.auth import AuthMiddleware
from gnews_server.config import settings
from gnews_server.gnews import mcp


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan)

# Middleware added last runs first: CORS wraps auth, so preflight requests get CORS headers.
app.add_middleware(AuthMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"], allow_headers=["*"])


@app.get("/.well-known/oauth-protected-resource/mcp")
async def oauth_protected_resource_metadata():
    metadata = {
        "resource": settings.MCP_RESOURCE_URL,
        "authorization_servers": [settings.WORKOS_AUTHKIT_DOMAIN],
        "bearer_methods_supported": ["header"],
    }
    if settings.REQUIRED_SCOPE:
        metadata["scopes_supported"] = [settings.REQUIRED_SCOPE]
    return metadata

mcp_server = mcp.streamable_http_app()

app.mount("/", mcp_server)

def main():
    uvicorn.run(app, host="localhost", port=settings.PORT, log_level="debug")


if __name__ == "__main__":
    main()
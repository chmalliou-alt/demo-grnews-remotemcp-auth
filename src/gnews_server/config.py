import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    # WorkOS AuthKit configuration
    # e.g. https://your-subdomain.authkit.app (no trailing slash)
    WORKOS_AUTHKIT_DOMAIN: str = os.environ.get("WORKOS_AUTHKIT_DOMAIN", "").rstrip("/")
    # The MCP endpoint URL, registered as a Resource Indicator in the WorkOS dashboard.
    # Access tokens carry it as their `aud` claim. e.g. https://mcp.example.com/mcp
    MCP_RESOURCE_URL: str = os.environ.get("MCP_RESOURCE_URL", "")
    # Public URL of this server's protected resource metadata,
    # e.g. https://mcp.example.com/.well-known/oauth-protected-resource/mcp
    RESOURCE_METADATA_URL: str = os.environ.get("RESOURCE_METADATA_URL", "")
    # Scope required for tools/call. Empty disables the check.
    REQUIRED_SCOPE: str = os.environ.get("REQUIRED_SCOPE", "gnews:read")

    # GNews API Key
    GNEWS_API_KEY: str = os.environ.get("GNEWS_API_KEY", "")

    # Server Port
    PORT: int = int(os.environ.get("PORT", 10000))

    def validate(self) -> None:
        for name in ("WORKOS_AUTHKIT_DOMAIN", "MCP_RESOURCE_URL", "RESOURCE_METADATA_URL", "GNEWS_API_KEY"):
            if not getattr(self, name):
                raise ValueError(f"{name} environment variable not set")


settings = Settings()
settings.validate()

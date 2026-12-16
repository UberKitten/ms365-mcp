"""Configuration loaded from environment variables."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the MS365 MCP server.

    All settings are loaded from environment variables prefixed with ``MS365_``.
    A ``.env`` file in the working directory is also consulted if present.
    """

    model_config = SettingsConfigDict(
        env_prefix="MS365_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Microsoft Entra app registration (client_credentials flow).
    tenant_id: str = Field(..., description="Azure AD tenant ID (GUID).")
    client_id: str = Field(..., description="Application (client) ID of the Entra app registration.")
    client_secret: str = Field(..., description="Client secret value for the Entra app.")

    # Default UPN the MCP operates against. Tools accept an optional `upn` override.
    default_upn: str = Field(..., description="Default user principal name for /users/{upn}/... calls.")

    # HTTP server bind.
    host: str = Field(default="0.0.0.0", description="Bind address for the streamable HTTP server.")  # ruff: ignore[hardcoded-bind-all-interfaces]
    port: int = Field(default=8000, ge=1, le=65535, description="Bind port for the streamable HTTP server.")
    path: str = Field(default="/mcp", description="URL path the FastMCP HTTP transport mounts at.")

    log_level: str = Field(default="INFO", description="Logging level: DEBUG, INFO, WARNING, ERROR.")


def load_settings() -> Settings:
    """Build a Settings instance from the environment."""
    return Settings()  # type: ignore[call-arg]  # pydantic-settings pulls from env

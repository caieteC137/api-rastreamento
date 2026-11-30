import os
from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class Settings:
    database_url: str
    jwt_issuer: str
    jwt_audience: str
    jwks_url: str
    environment: str = "production"
    demo_token_url: str | None = None

    @classmethod
    def from_env(cls):
        settings = cls(
            database_url=os.environ["DATABASE_URL"],
            jwt_issuer=os.environ["JWT_ISSUER"],
            jwt_audience=os.environ["JWT_AUDIENCE"],
            jwks_url=os.environ["JWKS_URL"],
            environment=os.getenv("APP_ENV", "production"),
            demo_token_url=os.getenv("DEMO_TOKEN_URL") or None,
        )
        if settings.environment != "development":
            if any(
                urlparse(url).scheme != "https" for url in (settings.jwt_issuer, settings.jwks_url)
            ):
                raise ValueError("JWT_ISSUER e JWKS_URL exigem HTTPS fora de desenvolvimento.")
            if settings.demo_token_url:
                raise ValueError("DEMO_TOKEN_URL só é permitido em desenvolvimento.")
        if not settings.database_url.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL deve usar postgresql+psycopg.")
        return settings

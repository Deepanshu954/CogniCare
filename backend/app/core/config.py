import json
import secrets
from typing import List, Optional, Union
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "CogniCare API"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"
    
    # Security & Tokens
    SECRET_KEY: str = ""  # signs the logins
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours for dev ease
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    RATE_LIMIT_ENABLED: bool = True

    # CORS
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "https://cognicare-frontend-xi.vercel.app",
        "https://cognicare-frontend-deepanshus-projects-13620ecc.vercel.app",
    ]

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            if v.startswith("[") and v.endswith("]"):
                try:
                    return json.loads(v)
                except Exception:
                    # Strip brackets and quotes
                    v = v.strip("[]").replace('"', "").replace("'", "")
            return [i.strip() for i in v.split(",") if i.strip()]
        elif isinstance(v, list):
            return v
        return ["http://localhost:3000", "http://127.0.0.1:3000"]

    # Database
    DATABASE_URL: str = "sqlite:///./cognicare.db"

    # AI & Speech Providers
    GEMINI_API_KEY: Optional[str] = None
    # "latest" always points to a current model; fixed versions get switched off after a while.
    GEMINI_LIVE_MODEL: str = "gemini-flash-latest"
    GEMINI_EXTENDED_MODEL: str = "gemini-flash-latest"
    
    USE_MOCK_AI: bool = False

    @model_validator(mode="after")
    def check_secret_key(self):
        """Anyone who knows the key can log in as anyone, so there is no default in the code."""
        if len(self.SECRET_KEY) >= 32:
            return self
        if self.APP_ENV == "production":
            raise ValueError("SECRET_KEY must be set to at least 32 random characters in production")
        self.SECRET_KEY = secrets.token_urlsafe(48)  # logins end when the server restarts
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()

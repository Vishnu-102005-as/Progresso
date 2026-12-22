import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


def _normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


class Settings:
    DATABASE_URL: str = _normalize_database_url(os.getenv("DATABASE_URL", ""))
    JWT_SECRET: str = os.getenv("JWT_SECRET", "change-me-in-env")
    JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")
    JWT_EXPIRE_MINUTES: int = int(os.getenv("JWT_EXPIRE_MINUTES", "720"))
    CORS_ORIGINS: list[str] = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
        if origin.strip()
    ]
    AUTH_ROUTE_HEX: str = os.getenv("AUTH_ROUTE_HEX", "e1a4c80b")
    ADMIN_ROUTE_HEX: str = os.getenv("ADMIN_ROUTE_HEX", "7f3a9c12")
    GUIDE_ROUTE_HEX: str = os.getenv("GUIDE_ROUTE_HEX", "4b8d0e5a")
    STUDENT_ROUTE_HEX: str = os.getenv("STUDENT_ROUTE_HEX", "9c2e6f14")


settings = Settings()

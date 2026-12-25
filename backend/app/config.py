from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict

REAL = {"google_token_url": "https://oauth2.googleapis.com/token", "google_api_url": "https://www.googleapis.com",
        "gmail_api_url": "https://gmail.googleapis.com", "people_api_url": "https://people.googleapis.com",
        "admin_api_url": "https://admin.googleapis.com", "ms_login_url": "https://login.microsoftonline.com",
        "graph_url": "https://graph.microsoft.com/v1.0"}


class Settings(BaseSettings):
    """All configuration comes from the environment. Provider URLs are operator settings only, never tenant input."""
    model_config = SettingsConfigDict(env_prefix="PORTAGE_", extra="ignore")
    app_name: str = "Portage"
    environment: str = "production"
    public_url: str = "http://localhost:8095"
    database_url: str = "postgresql+psycopg://portage_app:portage@db/portage"
    owner_database_url: str = ""
    app_db_password: str = ""
    redis_url: str = "redis://redis:6379/0"      # empty = desktop version, everything in one process
    log_file: str = ""
    secret_key: str = ""          # base64 Fernet keys, comma separated, newest first
    cookie_secure: bool = False
    session_hours: int = 12
    session_idle_minutes: int = 120
    s3_endpoint: str = ""
    s3_bucket: str = "portage"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"
    local_storage: str = "/data/objects"
    google_token_url: str = REAL["google_token_url"]
    google_auth_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_api_url: str = REAL["google_api_url"]
    gmail_api_url: str = REAL["gmail_api_url"]
    people_api_url: str = REAL["people_api_url"]
    admin_api_url: str = REAL["admin_api_url"]
    ms_login_url: str = REAL["ms_login_url"]
    graph_url: str = REAL["graph_url"]
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    anthropic_api_key: str = ""
    ai_model: str = "claude-opus-5-6"
    max_upload_mb: int = 512
    db_pool: int = 10
    stale_seconds: int = 90
    http_max_tries: int = 6
    sim_rate_scale: float = 1.0      # only used together with stand-in providers, real provider limits cannot be raised
    metrics_token: str = ""

    @property
    def simulated(self) -> bool:
        return any(getattr(self, k) != v for k, v in REAL.items())


@lru_cache
def settings() -> Settings:
    return Settings()

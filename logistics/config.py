"""Settings, read from environment variables only. No secrets live in code."""
import os
from dataclasses import dataclass, field


def _list(value: str) -> list[str]:
    return [v.strip().lower() for v in (value or "").split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    azure_tenant_id: str = ""
    azure_client_id: str = ""
    azure_client_secret: str = ""
    azure_redirect_uri: str = ""
    allowed_email_domain: str = "greenhouse.ca"
    session_secret: str = ""
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    owner_emails: list[str] = field(default_factory=list)
    app_timezone: str = "America/Toronto"
    stale_after_minutes: int = 120
    active_hours: tuple[int, int] = (6, 21)

    @property
    def authority(self) -> str:
        return f"https://login.microsoftonline.com/{self.azure_tenant_id}"

    def missing(self) -> list[str]:
        need = {
            "AZURE_TENANT_ID": self.azure_tenant_id,
            "AZURE_CLIENT_ID": self.azure_client_id,
            "AZURE_CLIENT_SECRET": self.azure_client_secret,
            "AZURE_REDIRECT_URI": self.azure_redirect_uri,
            "SESSION_SECRET": self.session_secret,
            "SUPABASE_URL": self.supabase_url,
            "SUPABASE_SERVICE_ROLE_KEY": self.supabase_service_role_key,
            "OWNER_EMAILS": ",".join(self.owner_emails),
        }
        return [k for k, v in need.items() if not v]


def load_settings(env: dict | None = None) -> Settings:
    e = os.environ if env is None else env
    start, _, end = (e.get("ACTIVE_HOURS") or "6-21").partition("-")
    return Settings(
        azure_tenant_id=e.get("AZURE_TENANT_ID", ""),
        azure_client_id=e.get("AZURE_CLIENT_ID", ""),
        azure_client_secret=e.get("AZURE_CLIENT_SECRET", ""),
        azure_redirect_uri=e.get("AZURE_REDIRECT_URI", ""),
        allowed_email_domain=(e.get("ALLOWED_EMAIL_DOMAIN") or "greenhouse.ca").lower(),
        session_secret=e.get("SESSION_SECRET", ""),
        supabase_url=(e.get("SUPABASE_URL") or "").rstrip("/"),
        supabase_service_role_key=e.get("SUPABASE_SERVICE_ROLE_KEY", ""),
        owner_emails=_list(e.get("OWNER_EMAILS", "")),
        app_timezone=e.get("APP_TIMEZONE") or "America/Toronto",
        stale_after_minutes=int(e.get("STALE_AFTER_MINUTES") or 120),
        active_hours=(int(start or 6), int(end or 21)),
    )

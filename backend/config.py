"""Core configuration for ForensicPulse Audit Clue workbench."""
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    audit_clue_base_url: str = "https://audit-clue.exe.xyz"
    audit_clue_token: str = ""
    cortea_token: str = ""
    audit_clue_team_name: str = ""
    audit_clue_team_id: str = ""
    audit_clue_expires_at: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    data_dir: Path = ROOT_DIR / "data"
    block_api_requests: bool = False

    # Vonage Verify v2 & Central OAuth Auditor Login
    vonage_api_base_url: str = "https://api.nexmo.com"
    vonage_application_id: str = ""
    vonage_private_key_path: str = ""
    vonage_private_key: str = ""
    vonage_api_key: str = ""
    vonage_api_secret: str = ""
    vonage_brand: str = "ForensicPulse"
    vonage_code_length: int = 6
    vonage_email_from: str = ""
    vonage_whatsapp_from: str = ""

    auth_secret_key: str = ""
    auth_token_ttl_seconds: int = 28800
    auth_cookie_secure: bool = False
    auth_dev_skip_enabled: bool = True
    auth_sandbox_mode: bool = False
    auditor_allowlist: str = ""
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:8000,http://127.0.0.1:8000,"
        "http://localhost:8011,http://127.0.0.1:8011"
    )

    # ClickHouse (embedded chDB default + optional ClickHouse Cloud HTTPS)
    clickhouse_host: str = ""
    clickhouse_port: int = 8443
    clickhouse_user: str = "default"
    clickhouse_password: str = ""
    clickhouse_database: str = "default"
    clickhouse_secure: bool = True

    # Aikido Zen runtime firewall
    aikido_token: str = ""
    aikido_block: bool = False
    aikido_zen_enabled: bool = False

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def auditor_allowlist_set(self) -> set[str]:
        return {p.strip() for p in self.auditor_allowlist.split(",") if p.strip()}

    def model_post_init(self, __context: object) -> None:
        if not self.audit_clue_token and self.cortea_token:
            self.audit_clue_token = self.cortea_token

    def dataset_dir(self, dataset: str) -> Path:
        p = self.data_dir / dataset
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()

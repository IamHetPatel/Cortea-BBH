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
    gemini_model: str = "gemini-3.8-flash"
    data_dir: Path = ROOT_DIR / "data"
    block_api_requests: bool = False

    def model_post_init(self, __context: object) -> None:
        if not self.audit_clue_token and self.cortea_token:
            self.audit_clue_token = self.cortea_token

    def dataset_dir(self, dataset: str) -> Path:
        p = self.data_dir / dataset
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()

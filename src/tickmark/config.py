"""Application settings and strict per-dataset path isolation."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DatasetName = Literal["practice", "final"]

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    audit_clue_base_url: str = Field(default="https://audit-clue.exe.xyz")
    audit_clue_token: str | None = Field(default=None)

    gemini_api_key: str | None = Field(default=None)
    google_api_key: str | None = Field(default=None)
    gemini_model: str = Field(default="gemini-2.5-pro")
    gemini_vision_model: str = Field(default="gemini-2.5-flash")

    practice_max_units: int = Field(default=100)
    final_stage1_units: int = Field(default=50)
    final_stage2_units: int = Field(default=100)
    final_hard_cap: int = Field(default=150)
    max_units_per_lead: int = Field(default=5)

    repo_root: Path = Field(default=REPO_ROOT)

    @property
    def effective_gemini_api_key(self) -> str | None:
        return self.gemini_api_key or self.google_api_key or None

    def raw_data_dir(self, dataset: DatasetName) -> Path:
        base = self.repo_root / "data"
        if not base.exists() and (self.repo_root.parent / "data").exists():
            base = self.repo_root.parent / "data"
        if dataset == "practice":
            return base
        return base / "final"

    def ledger_path(self, dataset: DatasetName) -> Path:
        return self.raw_data_dir(dataset) / "ledger.csv.gz"

    def records_zip_path(self, dataset: DatasetName) -> Path:
        return self.raw_data_dir(dataset) / "records.zip"

    def records_dir(self, dataset: DatasetName) -> Path:
        return self.raw_data_dir(dataset) / "records"

    def state_dir(self, dataset: DatasetName) -> Path:
        path = self.repo_root / "state" / dataset
        path.mkdir(parents=True, exist_ok=True)
        return path

    def duckdb_path(self, dataset: DatasetName) -> Path:
        return self.state_dir(dataset) / "analytics.duckdb"

    def sqlite_path(self, dataset: DatasetName) -> Path:
        return self.state_dir(dataset) / "state.sqlite3"

    def vault_dir(self, dataset: DatasetName) -> Path:
        path = self.state_dir(dataset) / "vault"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def max_units_for_dataset(self, dataset: DatasetName) -> int:
        return self.practice_max_units if dataset == "practice" else self.final_hard_cap


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()

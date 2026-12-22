"""应用配置：全部通过 STONE_* 环境变量覆盖，默认就能用内置 demo fixture 启动。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="STONE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "石头扫地机器人评论区避坑研判 API"
    app_version: str = "1.1.0"
    data_mode: str = "json"  # json | hbase
    fixture_path: Path = Field(default_factory=lambda: _project_root() / "backend" / "fixtures" / "demo_db.json")
    state_file: str | None = None  # 可选：把 demo 状态持久化为 JSON（部署卷里用）
    config_dir: Path = Field(default_factory=lambda: _project_root() / "config")
    cors_origins: str = ""
    max_evidence_limit: int = 50
    default_evidence_limit: int = 10

    @property
    def project_root(self) -> Path:
        return _project_root()

    @property
    def state_file_path(self) -> Path | None:
        if not self.state_file or not self.state_file.strip():
            return None
        return Path(self.state_file).expanduser().resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

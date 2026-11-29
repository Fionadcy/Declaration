"""应用配置。所有密钥只从环境变量读取，不写入代码或数据库。"""

from __future__ import annotations

from enum import Enum
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class ExternalMode(str, Enum):
    """外部调用的运行模式。"""

    live = "live"      # 只真实调用
    replay = "replay"  # 只读录制结果（演示推荐）
    auto = "auto"      # 优先录制结果，缺失时真实调用并记录


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_env: str = "dev"
    app_name: str = "申报材料预审系统"
    debug: bool = True
    log_level: str = "INFO"
    host: str = "0.0.0.0"
    port: int = 8000

    # Security
    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 720
    data_encryption_key: str = ""

    # PostgreSQL
    database_url: str = "postgresql+asyncpg://preaudit:preaudit@localhost:5432/preaudit"
    sync_database_url: str = "postgresql+psycopg://preaudit:preaudit@localhost:5432/preaudit"

    # DeepSeek
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"

    # Aliyun OCR
    aliyun_access_key_id: str = ""
    aliyun_access_key_secret: str = ""
    aliyun_ocr_endpoint: str = "ocr-api.cn-hangzhou.aliyuncs.com"

    # Tongyi Qwen-VL (DashScope OpenAI-compatible mode)
    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    qwen_vl_model: str = "qwen3-vl-plus"

    # OCR provider: qwen_vl | aliyun
    ocr_provider: str = "qwen_vl"

    # Demo reliability
    external_mode: ExternalMode = ExternalMode.auto
    cache_dir: Path = Path(".cache")
    graph_checkpointer: str = "memory"  # memory | postgres
    upload_max_mb: int = 30

    # Data
    data_dir: Path = Path("data")

    @property
    def llm_cache_dir(self) -> Path:
        return self.cache_dir / "llm"

    @property
    def ocr_cache_dir(self) -> Path:
        return self.cache_dir / "ocr"

    @property
    def vlm_cache_dir(self) -> Path:
        return self.cache_dir / "vlm"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def page_dir(self) -> Path:
        return self.data_dir / "pages"

    @property
    def crop_dir(self) -> Path:
        return self.data_dir / "crops"

    @property
    def report_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def demo_dir(self) -> Path:
        return self.data_dir / "demo"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

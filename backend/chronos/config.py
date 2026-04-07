from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    telegram_bot_token: str = ""
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embed_model: str = "text-embedding-3-small"

    data_dir: Path = Path("./data")
    session_heartbeat_minutes: int = 20
    chat_index_interval_hours: int = 8
    entity_promotion_threshold: int = 3

    # "conversational" — bot replies to every message
    # "treehole"       — bot only listens and saves, no replies
    bot_mode: str = "conversational"

    # Journal owner's name — used to track first-person references in the graph.
    # Set via OWNER_NAME in .env as an alternative to the Telegram onboarding flow.
    owner_name: str = ""

    api_host: str = "0.0.0.0"
    api_port: int = 8000

    @property
    def vault_dir(self) -> Path:
        return self.data_dir / "vault"

    @property
    def vault_journal_dir(self) -> Path:
        return self.data_dir / "vault" / "journal"

    @property
    def vault_chat_dir(self) -> Path:
        return self.data_dir / "vault" / "chat"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "db" / "chronos.db"

    @property
    def lance_dir(self) -> Path:
        return self.data_dir / "lance"

    @property
    def entities_dir(self) -> Path:
        return self.data_dir / "entities"

    @property
    def rollups_dir(self) -> Path:
        return self.data_dir / "vault" / "rollups"

    @property
    def kuzu_dir(self) -> Path:
        return self.data_dir / "kuzu"

    def ensure_dirs(self) -> None:
        for d in (
            self.vault_journal_dir,
            self.vault_chat_dir,
            self.db_path.parent,
            self.lance_dir,
            self.entities_dir / "people",
            self.rollups_dir,
            self.kuzu_dir.parent,  # kuzu_dir itself must not exist — Kuzu creates it
        ):
            d.mkdir(parents=True, exist_ok=True)


settings = Settings()

"""Application settings."""

from pydantic import PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process configuration, read from the environment."""

    model_config = SettingsConfigDict(env_prefix="SPIKE_")

    database_url: PostgresDsn = PostgresDsn("postgresql+psycopg://spike:spike@localhost:5432/spike")

    @property
    def libpq_url(self) -> str:
        """The database URL without the SQLAlchemy driver suffix, for psycopg and procrastinate."""
        return str(self.database_url).replace("postgresql+psycopg://", "postgresql://", 1)

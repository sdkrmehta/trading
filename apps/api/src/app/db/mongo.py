from __future__ import annotations

from typing import Any

from pymongo import AsyncMongoClient

from app.core.config import Settings


class MongoManager:
    """Manages lifecycle of the PyMongo AsyncMongoClient and database handle."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: AsyncMongoClient[dict[str, Any]] | None = None
        self._db: Any | None = None

    async def connect(self) -> None:
        if self._client is not None:
            return
        client: AsyncMongoClient[dict[str, Any]] = AsyncMongoClient(
            self._settings.mongodb_uri.get_secret_value(),
            tz_aware=True,
            serverSelectionTimeoutMS=5000,
        )
        self._client = client
        self._db = client[self._settings.mongodb_db_name]

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None
            self._db = None

    @property
    def db(self) -> Any:
        if self._db is None:
            raise RuntimeError("Database connection has not been initialized")
        return self._db

    async def ping(self) -> bool:
        if self._db is None:
            return False
        result = await self._db.command("ping")
        return bool(result.get("ok") == 1 or result.get("ok") == 1.0)

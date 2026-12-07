from __future__ import annotations

import copy
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from pymongo import DESCENDING, IndexModel
from pymongo.errors import DuplicateKeyError

from app.core.config import Settings
from app.db.mongo import MongoManager
from app.main import create_app
from app.services.media_storage import InMemoryObjectStorage


@dataclass
class _InsertOneResult:
    inserted_id: ObjectId


@dataclass
class _UpdateResult:
    matched_count: int
    modified_count: int


@dataclass
class _DeleteResult:
    deleted_count: int


def _extract_values(doc: Any, parts: list[str]) -> list[Any]:
    if not parts:
        return [doc]
    head, *tail = parts
    if isinstance(doc, list):
        out: list[Any] = []
        for elem in doc:
            out.extend(_extract_values(elem, parts))
        return out
    if isinstance(doc, dict) and head in doc:
        return _extract_values(doc[head], tail)
    return [None]


def _get_nested(doc: dict[str, Any], dotted_key: str) -> Any:
    values = _extract_values(doc, dotted_key.split("."))
    return values[0] if len(values) == 1 else values


def _match_operator(actual_vals: list[Any], expr: dict[str, Any]) -> bool:
    for op, target in expr.items():
        if op == "$type":
            if target == "string" and not any(isinstance(v, str) for v in actual_vals):
                return False
        elif op == "$in":
            if not any(v in target for v in actual_vals):
                return False
        elif op == "$ne":
            if any(v == target for v in actual_vals):
                return False
        elif op == "$gte":
            if not any(v is not None and v >= target for v in actual_vals):
                return False
        elif op == "$gt":
            if not any(v is not None and v > target for v in actual_vals):
                return False
        elif op == "$lte":
            if not any(v is not None and v <= target for v in actual_vals):
                return False
        elif op == "$lt":
            if not any(v is not None and v < target for v in actual_vals):
                return False
        else:
            return False
    return True


def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
    for key, expected in query.items():
        if key == "$or":
            branches = expected if isinstance(expected, list) else []
            if not any(_matches(doc, branch) for branch in branches):
                return False
            continue
        actual_vals = _extract_values(doc, key.split("."))
        if isinstance(expected, dict) and any(k.startswith("$") for k in expected):
            if not _match_operator(actual_vals, expected):
                return False
            continue
        if not any(v == expected for v in actual_vals):
            return False
    return True


class _InMemoryCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs
        self._sort_key: str | None = None
        self._sort_dir: int = 1
        self._skip: int = 0
        self._limit: int | None = None

    def sort(self, key: str, direction: int = 1) -> _InMemoryCursor:
        self._sort_key = key
        self._sort_dir = direction
        return self

    def skip(self, count: int) -> _InMemoryCursor:
        self._skip = count
        return self

    def limit(self, count: int) -> _InMemoryCursor:
        self._limit = count
        return self

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        rows = [copy.deepcopy(doc) for doc in self._docs]
        if self._sort_key is not None:
            rows.sort(
                key=lambda d: _get_nested(d, self._sort_key) or "",
                reverse=(self._sort_dir == DESCENDING or self._sort_dir < 0),
            )
        rows = rows[self._skip :]
        cap = self._limit if self._limit is not None else length
        if cap is not None:
            rows = rows[:cap]
        return rows


class InMemoryCollection:
    """Async in-memory collection enforcing unique indexes when mongod is absent."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._docs: list[dict[str, Any]] = []
        self._indexes: list[IndexModel] = []

    async def create_indexes(self, indexes: list[IndexModel]) -> list[str]:
        existing_names = {idx.document.get("name"): i for i, idx in enumerate(self._indexes)}
        created: list[str] = []
        for idx in indexes:
            idx_name = str(idx.document.get("name") or len(self._indexes))
            if idx_name in existing_names:
                existing_idx = self._indexes[existing_names[idx_name]]
                if dict(existing_idx.document) != dict(idx.document):
                    from pymongo.errors import OperationFailure

                    raise OperationFailure(
                        f"IndexKeySpecsConflict for existing index '{idx_name}'",
                        code=86,
                    )
            else:
                self._indexes.append(idx)
                existing_names[idx_name] = len(self._indexes) - 1
            created.append(idx_name)
        return created

    async def index_information(self) -> dict[str, dict[str, Any]]:
        info: dict[str, dict[str, Any]] = {"_id_": {"v": 2, "key": [("_id", 1)]}}
        for idx in self._indexes:
            doc = idx.document
            name = str(doc.get("name") or "")
            entry: dict[str, Any] = {
                "v": 2,
                "key": list(doc["key"].items()),
            }
            if doc.get("unique"):
                entry["unique"] = True
            if doc.get("partialFilterExpression") is not None:
                entry["partialFilterExpression"] = doc["partialFilterExpression"]
            if doc.get("expireAfterSeconds") is not None:
                entry["expireAfterSeconds"] = doc["expireAfterSeconds"]
            info[name] = entry
        return info

    async def drop_index(self, index_or_name: str) -> None:
        for i, idx in enumerate(self._indexes):
            if str(idx.document.get("name") or "") == index_or_name:
                self._indexes.pop(i)
                return
        from pymongo.errors import OperationFailure

        raise OperationFailure(f"index not found with name [{index_or_name}]", code=27)

    def _check_unique(self, candidate: dict[str, Any], ignore_id: ObjectId | None = None) -> None:
        for idx in self._indexes:
            doc = idx.document
            if not doc.get("unique"):
                continue
            partial = doc.get("partialFilterExpression")
            if partial and not _matches(candidate, partial):
                continue
            key_fields = list(doc["key"].keys())
            candidate_tuple = tuple(_get_nested(candidate, f) for f in key_fields)
            for existing in self._docs:
                if ignore_id is not None and existing["_id"] == ignore_id:
                    continue
                if partial and not _matches(existing, partial):
                    continue
                existing_tuple = tuple(_get_nested(existing, f) for f in key_fields)
                if candidate_tuple == existing_tuple:
                    raise DuplicateKeyError(f"Duplicate key on {self.name}.{doc.get('name')}")

    async def insert_one(self, document: dict[str, Any]) -> _InsertOneResult:
        stored = copy.deepcopy(document)
        if "_id" not in stored:
            stored["_id"] = ObjectId()
        self._check_unique(stored)
        self._docs.append(stored)
        return _InsertOneResult(inserted_id=stored["_id"])

    async def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        for doc in self._docs:
            if _matches(doc, query):
                return copy.deepcopy(doc)
        return None

    def find(self, query: dict[str, Any]) -> _InMemoryCursor:
        matched = [doc for doc in self._docs if _matches(doc, query)]
        return _InMemoryCursor(matched)

    def _apply_update(self, candidate: dict[str, Any], update: dict[str, Any]) -> None:
        if "$set" in update:
            for k, v in update["$set"].items():
                candidate[k] = copy.deepcopy(v)
        if "$inc" in update:
            for k, v in update["$inc"].items():
                candidate[k] = candidate.get(k, 0) + v

    async def update_one(self, query: dict[str, Any], update: dict[str, Any]) -> _UpdateResult:
        for doc in self._docs:
            if _matches(doc, query):
                candidate = copy.deepcopy(doc)
                self._apply_update(candidate, update)
                self._check_unique(candidate, ignore_id=doc["_id"])
                doc.clear()
                doc.update(candidate)
                return _UpdateResult(matched_count=1, modified_count=1)
        return _UpdateResult(matched_count=0, modified_count=0)

    async def find_one_and_update(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        *,
        sort: list[tuple[str, int]] | None = None,
        return_document: Any = False,
    ) -> dict[str, Any] | None:
        matched = [doc for doc in self._docs if _matches(doc, query)]
        if not matched:
            return None
        if sort:
            sort_key, sort_dir = sort[0]
            matched.sort(
                key=lambda d: _get_nested(d, sort_key) or "",
                reverse=(sort_dir == DESCENDING or sort_dir < 0),
            )
        target = matched[0]
        before = copy.deepcopy(target)
        candidate = copy.deepcopy(target)
        self._apply_update(candidate, update)
        self._check_unique(candidate, ignore_id=target["_id"])
        target.clear()
        target.update(candidate)
        after_flag = bool(getattr(return_document, "value", return_document))
        return copy.deepcopy(target) if after_flag else before

    async def delete_one(self, query: dict[str, Any]) -> _DeleteResult:
        for i, doc in enumerate(self._docs):
            if _matches(doc, query):
                self._docs.pop(i)
                return _DeleteResult(deleted_count=1)
        return _DeleteResult(deleted_count=0)

    async def count_documents(self, query: dict[str, Any]) -> int:
        return sum(1 for doc in self._docs if _matches(doc, query))


class InMemoryDatabase:
    def __init__(self) -> None:
        self._collections: dict[str, InMemoryCollection] = {}
        self.fail_ping = False

    def __getitem__(self, name: str) -> InMemoryCollection:
        if name not in self._collections:
            self._collections[name] = InMemoryCollection(name)
        return self._collections[name]

    async def command(self, name: str) -> dict[str, Any]:
        if name == "ping":
            if self.fail_ping:
                raise ConnectionError("Simulated MongoDB ping failure")
            return {"ok": 1}
        raise ValueError(f"Unsupported command in test double: {name}")


class InMemoryMongoManager(MongoManager):
    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._in_memory_db = InMemoryDatabase()

    async def connect(self) -> None:
        self._db = self._in_memory_db

    async def close(self) -> None:
        self._db = None

    async def ping(self) -> bool:
        if self._db is None:
            return False
        res = await self._db.command("ping")
        return bool(res.get("ok") == 1)


def make_test_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "app_env": "development",
        "session_secret": "test-session-secret-minimum-32-chars-long",
        "credentials_encryption_key": Fernet.generate_key().decode("utf-8"),
        "allowed_origins": "http://localhost:3000,http://testserver",
        "auth_rate_limit_max_attempts": 5,
        "auth_rate_limit_window_seconds": 300,
        "mongodb_uri": os.environ.get("TEST_MONGODB_URI", "mongodb://localhost:27017"),
        "mongodb_db_name": os.environ.get("TEST_MONGODB_DB_NAME", "trading_journal_pytest"),
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)  # type: ignore[call-arg]


@asynccontextmanager
async def create_test_client(
    *,
    ai_gateway_override: Any = None,
    fx_transport_override: Any = None,
    exness_transport_factory: Any = None,
    storage_override: Any = None,
    base_url: str = "http://testserver",
    client_headers: dict[str, str] | None = None,
    **setting_overrides: Any,
) -> AsyncIterator[tuple[AsyncClient, Any, Settings]]:
    settings = make_test_settings(**setting_overrides)
    use_real_mongo = bool(os.environ.get("TEST_MONGODB_URI"))

    mongo_manager: MongoManager
    if use_real_mongo:
        db_name = f"tj_test_{ObjectId()}"
        settings = make_test_settings(mongodb_db_name=db_name, **setting_overrides)
        mongo_manager = MongoManager(settings)
    else:
        mongo_manager = InMemoryMongoManager(settings)

    storage = storage_override if storage_override is not None else InMemoryObjectStorage()
    app = create_app(
        settings_override=settings,
        mongo_override=mongo_manager,
        storage_override=storage,
        ai_gateway_override=ai_gateway_override,
        fx_transport_override=fx_transport_override,
    )
    if exness_transport_factory is not None:
        app.state.exness_transport_factory = exness_transport_factory

    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url=base_url,
            headers=client_headers,
        ) as client:
            yield client, mongo_manager, settings

    if use_real_mongo and mongo_manager._client is not None:
        await mongo_manager._client.drop_database(settings.mongodb_db_name)


@pytest.fixture
async def test_client_bundle() -> AsyncIterator[tuple[AsyncClient, Any, Settings]]:
    async with create_test_client() as bundle:
        yield bundle


def sanitize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()

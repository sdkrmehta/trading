from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

ScreenshotStage = Literal["pre_trade", "entry", "in_trade", "exit", "post_trade"]


class MediaAssetPublic(BaseModel):
    id: str
    user_id: str
    trade_id: str | None = None
    trade_plan_id: str | None = None
    journal_entry_id: str | None = None
    strategy_id: str | None = None
    stage: ScreenshotStage
    timeframe: str = ""
    caption: str = ""
    mime_type: str
    width: int
    height: int
    size_bytes: int
    sha256_hash: str
    exif_stripped: bool
    original_url: str
    thumbnail_url: str
    created_at: datetime

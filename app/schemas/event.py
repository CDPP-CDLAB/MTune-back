from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class EventIn(BaseModel):
    """서버가 채우는 값(participant_id, session_id, week, arm, is_synthetic, server_ts)은
    클라이언트가 보내도 무시된다."""

    event_name: str = Field(max_length=50)
    page_path: str | None = Field(default=None, max_length=60)
    target_testid: str | None = Field(default=None, max_length=60)
    payload: dict[str, Any] | None = None   # 서버가 화이트리스트로 필터링한다
    client_ts: datetime | None = None
    pos_x: int | None = None
    pos_y: int | None = None
    scroll_depth_pct: int | None = None
    viewport_w: int | None = None
    viewport_h: int | None = None


class EventBatchIn(BaseModel):
    events: list[EventIn] = Field(max_length=200)

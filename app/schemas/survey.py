from datetime import datetime

from pydantic import BaseModel, Field

INSTRUMENTS = ("PHQ9", "SAM", "UMUX_LITE", "SOCIAL_PRESENCE")
PHASES = ("screening", "pre", "post", "exit")


class SurveyStartIn(BaseModel):
    instrument: str
    phase: str


class SurveyStartOut(BaseModel):
    response_id: int
    already_submitted: bool = False


class SurveyItemIn(BaseModel):
    """문항 하나를 응답할 때마다 즉시 저장한다 — 도중 이탈 지점을 남기기 위함(RQ3b)."""

    response_id: int
    item_code: str = Field(max_length=30)
    value: int
    first_focus_at: datetime | None = None
    change_count: int = 0


class SurveySubmitIn(BaseModel):
    response_id: int


class SurveySubmitOut(BaseModel):
    ok: bool
    next_path: str | None = None

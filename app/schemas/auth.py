from datetime import date, datetime

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    name: str = Field(min_length=1, max_length=30)
    phone: str = Field(min_length=9, max_length=20)
    date_of_birth: date
    pin: str = Field(min_length=4, max_length=4)


class Progress(BaseModel):
    """그 주차에서 어디까지 했는가 — 프론트 라우트 가드가 이걸로 진입 페이지를 정한다."""

    pre_done: bool = False
    intervention_done: bool = False
    post_done: bool = False
    completed: bool = False


class SessionOut(BaseModel):
    """로그인 성공 / GET /api/auth/me 공용.

    ⚠️ 이름·전화번호·생년월일은 절대 넣지 않는다. participant_code도 타인에게는 노출되지 않지만
    본인 확인용으로만 내려준다.
    """

    participant_code: str
    arm: str | None
    week: int | None
    session_id: int | None = None
    window: str = "in_week"          # in_week | before_start | after_end | between_weeks | not_assigned
    progress: Progress = Progress()
    next_path: str


class LoginLocked(BaseModel):
    reason: str = "locked"
    locked_until: datetime

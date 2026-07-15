"""관리자 DTO — 여기서만 이름·전화번호가 응답에 나간다 (문자 발송 명단).
그 외 참가자용 API는 절대 개인정보를 내보내지 않는다.
"""
from datetime import date, datetime

from pydantic import BaseModel, Field


class AdminLoginIn(BaseModel):
    password: str


class OverviewOut(BaseModel):
    enrolled: int
    capacity: int
    recruitment_open: bool
    assigned: int
    open_crisis: int
    weeks: list[dict]        # [{week, arm, started, completed, missed}]


class ParticipantOut(BaseModel):
    participant_id: int
    participant_code: str
    display_nickname: str
    arm: str | None
    status: str
    gender: str
    birth_year: int | None
    phq9_baseline_score: int
    phq9_exit_score: int | None
    enrolled_at: datetime
    weeks_completed: list[int]


class AssignmentRowOut(BaseModel):
    participant_id: int
    participant_code: str
    phq9_baseline_score: int
    arm: str


class AssignmentCommitIn(BaseModel):
    rows: list[AssignmentRowOut]


class SmsRowOut(BaseModel):
    """문자 발송 명단 — 연구팀이 수동 발송하고 체크한다."""

    participant_id: int
    participant_code: str
    full_name: str
    phone: str
    sent: bool


class SmsMarkIn(BaseModel):
    participant_id: int
    week: int = Field(ge=1, le=3)
    template_code: str = "week_invite"
    sent: bool = True


class PlaylistIn(BaseModel):
    genre_tag: str
    week: int = Field(ge=1, le=3)
    title: str = Field(max_length=80)
    description: str | None = None


class PlaylistPatchIn(BaseModel):
    title: str | None = Field(default=None, max_length=80)
    description: str | None = None
    is_active: bool | None = None


class AdminTrackOut(BaseModel):
    track_id: int
    playlist_id: int
    track_order: int
    title: str
    artist: str | None
    audio_url: str
    duration_sec: int
    comment_count: int


class AdminPlaylistOut(BaseModel):
    playlist_id: int
    genre_tag: str
    week: int
    title: str
    description: str | None
    is_active: bool
    tracks: list[AdminTrackOut]


class SeedCommentIn(BaseModel):
    track_id: int
    week: int = Field(ge=1, le=3)
    position_sec: int = Field(ge=0, le=300)
    nickname: str = Field(max_length=30)
    body: str = Field(min_length=1, max_length=200)


class AdminCommentOut(BaseModel):
    comment_id: int
    track_id: int
    week: int
    position_sec: int
    nickname: str
    body: str
    is_seed: bool
    participant_code: str | None = None


class SeedSongOut(BaseModel):
    song_id: int
    title_ko: str | None
    lyrics_ko: str | None
    audio_url: str | None
    duration_sec: int | None
    genre_tag: str
    vocal_preference: str
    nickname: str | None


class CrisisOut(BaseModel):
    id: int
    participant_code: str
    week: int | None
    source: str
    detail: str | None
    detected_at: datetime
    handled_at: datetime | None
    action_note: str | None


class CrisisHandleIn(BaseModel):
    action_note: str
    handled_by: str = Field(max_length=40)


class ConfigOut(BaseModel):
    capacity: int
    recruitment_open: bool
    close_reason: str | None
    study_start_date: date
    week1_start: date
    week1_end: date
    week2_start: date
    week2_end: date
    week3_start: date
    week3_end: date
    phq9_exclude_threshold: int
    retention_years: int


class ConfigPatchIn(BaseModel):
    capacity: int | None = None
    recruitment_open: bool | None = None
    week1_start: date | None = None
    week1_end: date | None = None
    week2_start: date | None = None
    week2_end: date | None = None
    week3_start: date | None = None
    week3_end: date | None = None

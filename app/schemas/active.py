"""Active arm DTO.

⚠️ **SharedSongOut에 emotion_text 필드가 없다.** 이것이 유출 방지의 핵심이다 —
ORM 객체를 그대로 반환하지 않고 이 모델로만 직렬화하므로, 실수로도 감정 텍스트가 나갈 수 없다.
타인에게 노출되는 것: 오디오 · 제목 · 가사 · 닉네임뿐.
"""
from pydantic import BaseModel, Field, field_validator

from app.models.song import GENRE_TAGS, VOCALS

EMOTION_MIN, EMOTION_MAX = 30, 1000


class SongCreateIn(BaseModel):
    emotion_text: str = Field(min_length=EMOTION_MIN, max_length=EMOTION_MAX)
    vocal_preference: str = "female"
    genre_tag: str

    @field_validator("vocal_preference")
    @classmethod
    def _vocal(cls, v: str) -> str:
        if v not in VOCALS:
            raise ValueError(f"vocal_preference는 {VOCALS} 중 하나여야 합니다.")
        return v

    @field_validator("genre_tag")
    @classmethod
    def _genre(cls, v: str) -> str:
        if v not in GENRE_TAGS:
            raise ValueError(f"genre_tag는 {GENRE_TAGS} 중 하나여야 합니다.")
        return v


class SongCreateOut(BaseModel):
    song_id: int
    status: str
    queue_position: int
    attempt_no: int


class SongStatusOut(BaseModel):
    song_id: int
    status: str                    # pending | generating | succeeded | failed | blocked_crisis
    queue_position: int = 0
    elapsed_ms: int | None = None
    title_ko: str | None = None
    lyrics_ko: str | None = None
    audio_url: str | None = None
    duration_sec: int | None = None
    error: str | None = None


class MySongOut(BaseModel):
    """내 곡 (아카이브 재청취용). 감정 텍스트는 화면에 쓰지 않으므로 내려주지 않는다."""

    song_id: int
    week: int | None
    attempt_no: int | None
    title_ko: str | None
    lyrics_ko: str | None
    audio_url: str | None
    duration_sec: int | None
    genre_tag: str
    vocal_preference: str
    status: str
    is_shared: bool


class SharedSongOut(BaseModel):
    """타인 공유곡. participant_code도, emotion_text도 없다."""

    song_id: int
    title_ko: str | None
    lyrics_ko: str | None          # 가사는 항상 펼쳐서 보여준다 (접지 않는다)
    audio_url: str | None
    duration_sec: int | None
    genre_tag: str
    nickname: str


class ActiveStateOut(BaseModel):
    week: int
    attempts_used: int
    attempts_max: int
    my_songs: list[MySongOut]


class ShareIn(BaseModel):
    shared: bool


class ShareOut(BaseModel):
    is_shared: bool

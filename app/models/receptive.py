"""study 스키마 — Receptive arm (플레이리스트 · 트랙 · 댓글) + 청취 로그.

댓글 노출 범위 = 같은 주차만. 3주차 참가자는 1주차 댓글을 보지 않는다.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Playlist(Base):
    __tablename__ = "study_playlist"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    genre_tag: Mapped[str] = mapped_column(String(20))
    week: Mapped[int] = mapped_column(SmallInteger)          # (genre_tag, week) = 플레이리스트 1개
    title: Mapped[str] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Track(Base):
    __tablename__ = "study_track"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    playlist_id: Mapped[int] = mapped_column(Integer)
    track_order: Mapped[int] = mapped_column(SmallInteger)   # 1~3
    title: Mapped[str] = mapped_column(String(80))
    artist: Mapped[str | None] = mapped_column(String(60))
    audio_url: Mapped[str] = mapped_column(Text)
    duration_sec: Mapped[int] = mapped_column(SmallInteger)  # 최대 300초


class PlaylistSelection(Base):
    """참가자 × 주차 = 1선택. 매주 새로 고른다."""

    __tablename__ = "study_playlist_selection"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int] = mapped_column(Integer)
    session_id: Mapped[int | None] = mapped_column(Integer)
    week: Mapped[int] = mapped_column(SmallInteger)
    playlist_id: Mapped[int] = mapped_column(Integer)
    selected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Comment(Base):
    """타임스탬프 댓글 (시드 + 참가자). RQ2c의 작성 개수를 여기서 집계한다."""

    __tablename__ = "study_comment"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_id: Mapped[int] = mapped_column(Integer)
    week: Mapped[int] = mapped_column(SmallInteger)                 # 노출 필터
    is_seed: Mapped[bool] = mapped_column(Boolean, default=False)
    participant_id: Mapped[int | None] = mapped_column(Integer)     # 시드면 NULL
    session_id: Mapped[int | None] = mapped_column(Integer)
    display_nickname: Mapped[str] = mapped_column(String(30))
    position_sec: Mapped[int] = mapped_column(SmallInteger)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Listen(Base):
    """한 행 = 재생 시작 ~ 정지/이탈 1회.
    일시정지 후 이어듣기 → 같은 행에 listened_sec 누적. 끝까지 듣고 다시 재생 → 새 행.
    track_id(Receptive) 또는 song_id(Active) 중 정확히 하나만 채워진다.
    """

    __tablename__ = "study_listen"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int] = mapped_column(Integer)
    session_id: Mapped[int | None] = mapped_column(Integer)
    week: Mapped[int] = mapped_column(SmallInteger)
    track_id: Mapped[int | None] = mapped_column(Integer)
    song_id: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    listened_sec: Mapped[int | None] = mapped_column(SmallInteger)   # 실제 오디오 재생 초
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False)

"""Receptive arm DTO.

댓글 응답에 **작성자 식별자(participant_id / participant_code)를 넣지 않는다.** 닉네임만 나간다.
"""
from pydantic import BaseModel, Field


class PlaylistOut(BaseModel):
    playlist_id: int
    genre_tag: str
    title: str
    description: str | None = None
    track_count: int
    total_duration_sec: int


class PlaylistsOut(BaseModel):
    week: int
    selected_playlist_id: int | None = None
    playlists: list[PlaylistOut]


class SelectionIn(BaseModel):
    playlist_id: int


class CommentOut(BaseModel):
    comment_id: int
    position_sec: int
    nickname: str
    body: str
    is_seed: bool


class TrackOut(BaseModel):
    track_id: int
    track_order: int
    title: str
    artist: str | None = None
    audio_url: str
    duration_sec: int
    comments: list[CommentOut]      # 같은 주차 댓글만 (시드 + 참가자)


class TracksOut(BaseModel):
    playlist_id: int
    tracks: list[TrackOut]


class CommentIn(BaseModel):
    position_sec: int = Field(ge=0, le=300)
    body: str = Field(min_length=1, max_length=200)

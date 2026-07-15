"""이벤트 수집 — payload 화이트리스트 + 세션 값 주입.

⚠️ study 스키마는 **분석자 계정이 읽는다.** payload에 개인정보가 들어가면 스키마 분리가 무의미해진다.
프론트가 실수로 보내도 서버가 버린다 — 허용된 키만 통과시킨다.

절대 저장하지 않는 것: 이름 · 전화번호 · 생년월일 · PIN · 감정 텍스트 원문 · 댓글 본문
(감정 텍스트와 댓글은 **글자 수(char_count)만** 받는다)
"""
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.event import EventLog

# 이벤트 카탈로그 26종 (MTune_이벤트로깅_명세.md §3)
ALLOWED_EVENTS: frozenset[str] = frozenset(
    {
        # 페이지 (3)
        "page_view", "page_exit", "visibility_change",
        # 설문 (3)
        "survey_started", "item_focused", "item_answered",
        # Active 개입 (10)
        "emotion_text_focused", "emotion_text_changed", "vocal_selected", "genre_selected",
        "music_gen_started", "music_gen_completed", "music_gen_failed",
        "song_played", "song_paused", "song_seeked", "song_shared", "song_unshared",
        "others_song_opened",
        # Receptive 개입 (7)
        "playlist_selected", "track_played", "track_paused", "track_seeked", "track_completed",
        "seed_comment_shown", "comment_composer_focused", "comment_submitted", "comment_abandoned",
        # 마찰 신호 (5)
        "dead_click", "rage_click", "scroll_depth", "api_error", "form_validation_failed",
        # 로그인 (3)
        "login_success", "login_failed", "login_locked",
    }
)

# payload에 허용되는 키 (API 명세서 §8)
ALLOWED_PAYLOAD_KEYS: frozenset[str] = frozenset(
    {
        "item_code", "value", "is_change", "time_since_focus_ms", "instrument", "phase",
        "char_count", "attempt_no", "duration_ms", "error_type", "genre", "vocal",
        "song_id", "track_id", "comment_id", "position_sec", "is_seed",
        "click_count", "window_ms", "max_pct", "dwell_ms", "active_ms", "scroll_max_pct",
        "exit_type", "state", "endpoint", "status", "field", "reason", "fail_count",
        "locked_until", "queue_wait_ms",
    }
)

_SMALLINT_MAX = 32767


def sanitize_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    """허용 키만 남긴다. 나머지는 조용히 버린다(요청을 실패시키지 않는다 — 로그는 부가 기능이다)."""
    if not payload:
        return {}
    return {k: v for k, v in payload.items() if k in ALLOWED_PAYLOAD_KEYS}


def _clamp(v: int | None) -> int | None:
    """SMALLINT 범위를 벗어난 좌표·뷰포트 값이 들어와도 INSERT가 깨지지 않게 한다."""
    if v is None:
        return None
    return max(-_SMALLINT_MAX - 1, min(_SMALLINT_MAX, int(v)))


async def record_events(
    db: AsyncSession,
    raw_events: list[dict[str, Any]],
    *,
    participant_id: int | None,
    session_id: int | None,
    week: int | None,
    arm: str | None,
    is_synthetic: bool,
    anon_session_key: str | None,
) -> int:
    """배치 저장. participant_id·session_id·week·arm·is_synthetic·server_ts는
    클라이언트가 보낸 값을 쓰지 않고 **서버 세션에서 채운다.**"""
    now = datetime.now(settings.tz)
    saved = 0

    for e in raw_events:
        name = e.get("event_name")
        if name not in ALLOWED_EVENTS:
            continue   # 카탈로그에 없는 이벤트는 버린다

        db.add(
            EventLog(
                participant_id=participant_id,
                session_id=session_id,
                anon_session_key=anon_session_key if participant_id is None else None,
                week=week,
                arm=arm,
                event_name=name,
                page_path=(e.get("page_path") or None),
                target_testid=(e.get("target_testid") or None),
                payload=sanitize_payload(e.get("payload")),
                viewport_w=_clamp(e.get("viewport_w")),
                viewport_h=_clamp(e.get("viewport_h")),
                pos_x=_clamp(e.get("pos_x")),
                pos_y=_clamp(e.get("pos_y")),
                scroll_depth_pct=_clamp(e.get("scroll_depth_pct")),
                is_synthetic=is_synthetic,
                client_ts=e.get("client_ts"),
                server_ts=now,
            )
        )
        saved += 1

    await db.flush()
    return saved

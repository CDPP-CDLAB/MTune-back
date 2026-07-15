"""안전장치 — crisis_event 생성 (트리거 3종).

| source   | 조건                          | 참가자에게 보이는 것        | 연구팀 |
|----------|-------------------------------|-----------------------------|--------|
| phq9-9   | PHQ-9 9번 문항 >= 1           | 아무것도 안 보임 (흐름 그대로) | 관리자 화면 배지 |
| gemini   | 감정 텍스트 crisis_flag=true  | 곡 생성 중단 + 도움 리소스   | 배지 |
| manual   | 연구팀 수동 등록              | —                           | — |

phq9-9는 총점 15↑ 배제와 **별개**다. 총점이 통과 범위(예: 12점)여도 9번 문항에 응답이 있으면 발생한다.
"""
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.participant import CrisisEvent


async def create_crisis_event(
    db: AsyncSession,
    participant_id: int,
    source: str,                    # 'phq9-9' | 'gemini' | 'manual'
    week: int | None = None,
    song_id: int | None = None,
    detail: str | None = None,
) -> CrisisEvent:
    event = CrisisEvent(
        participant_id=participant_id,
        week=week,
        source=source,
        song_id=song_id,
        detail=detail,
        detected_at=datetime.now(settings.tz),
    )
    db.add(event)
    await db.flush()
    return event

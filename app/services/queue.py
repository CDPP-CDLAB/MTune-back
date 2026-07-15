"""곡 생성 작업 큐 — **동시 실행 1건** (Mureka Trial 플랜 제약).

동시에 두 명이 "내 노래 만들기"를 누르면 두 번째 요청은 Mureka에서 거절된다.
그래서 실패가 아니라 **대기**로 흡수한다. 대기 순번을 참가자에게 정직하게 보여주고,
대기 시간(queue_wait_ms)을 이벤트로 남긴다 — 이 대기 자체가 RQ3의 이탈 지점이 될 수 있다.

프로세스 내부 asyncio 큐다 (Redis 없음). 백엔드 컨테이너가 1개라는 전제 —
워커를 늘리려면 DB 기반 잠금으로 바꿔야 한다.
"""
import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable

from app.core.config import settings

logger = logging.getLogger(__name__)

_semaphore: asyncio.Semaphore | None = None
_waiting: deque[int] = deque()      # 대기 중인 song_id (순번 계산용)
_running: set[int] = set()


def _sem() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(max(1, settings.MUREKA_CONCURRENCY))
    return _semaphore


def queue_position(song_id: int) -> int:
    """앞에 몇 명이 있는가. 실행 중이면 0."""
    if song_id in _running:
        return 0
    try:
        return list(_waiting).index(song_id) + 1
    except ValueError:
        return 0


def submit(song_id: int, job: Callable[[], Awaitable[None]]) -> None:
    """작업을 큐에 넣고 즉시 반환한다 (요청은 202로 끝난다)."""
    _waiting.append(song_id)

    async def _run() -> None:
        async with _sem():
            if song_id in _waiting:
                _waiting.remove(song_id)
            _running.add(song_id)
            try:
                await job()
            except Exception:
                logger.exception("곡 생성 작업 실패 (song_id=%s)", song_id)
            finally:
                _running.discard(song_id)

    asyncio.create_task(_run())

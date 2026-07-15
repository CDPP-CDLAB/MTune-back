"""Mureka V8 — 가사 + 스타일 프롬프트 → mp3.

· 생성은 비동기다: generate로 작업을 만들고 query로 폴링한다 (보통 30~90초).
· **Trial 플랜은 동시 요청 1건** 제한 → 호출부(queue.py)가 동시 실행 수를 1로 묶는다.
· 완성 mp3는 우리 스토리지로 복사한다 (Mureka가 준 URL은 만료될 수 있다).

⚠️ 엔드포인트·응답 필드는 실제 키로 1회 검증이 필요하다.
   응답 파싱은 방어적으로 작성했고, 원본은 study_llm_call.response_raw에 그대로 남는다.
"""
import asyncio
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import settings
from app.services.prompts import MUREKA_MODEL

BASE_URL = "https://api.mureka.ai"
GENERATE_URL = f"{BASE_URL}/v1/song/generate"
QUERY_URL = f"{BASE_URL}/v1/song/query"

POLL_INTERVAL_SEC = 5
POLL_TIMEOUT_SEC = 300           # 5분. 넘으면 실패 처리
FAILED_STATES = {"failed", "timeouted", "cancelled"}
SUCCESS_STATES = {"succeeded", "success", "completed"}


@dataclass
class MurekaResult:
    audio_url: str
    duration_sec: int | None
    raw: str
    task_id: str


class MurekaError(Exception):
    pass


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {settings.MUREKA_API_KEY}",
        "Content-Type": "application/json",
    }


def _pick_audio(data: dict[str, Any]) -> tuple[str | None, int | None]:
    """응답에서 오디오 URL과 길이를 찾는다. 필드명이 바뀌어도 견디도록 넓게 탐색한다."""
    choices = data.get("choices") or data.get("songs") or []
    if isinstance(choices, list) and choices:
        first = choices[0]
        url = first.get("url") or first.get("audio_url") or first.get("mp3_url")
        duration = first.get("duration") or first.get("duration_ms")
        # Mureka는 duration을 ms로 주는 경우가 있다
        if isinstance(duration, (int, float)) and duration > 1000:
            duration = int(duration / 1000)
        return url, (int(duration) if isinstance(duration, (int, float)) else None)

    url = data.get("url") or data.get("audio_url")
    return url, None


async def generate(
    lyrics: str,
    style_prompt: str,
    *,
    on_call: Any = None,   # async (request, response_raw, attempt, latency_ms, success, error) -> None
) -> MurekaResult:
    if not settings.MUREKA_API_KEY:
        raise MurekaError("MUREKA_API_KEY가 설정되지 않았습니다.")

    request = {"lyrics": lyrics, "prompt": style_prompt, "model": MUREKA_MODEL}
    started = time.perf_counter()

    async with httpx.AsyncClient(timeout=60) as client:
        # 1) 작업 생성
        try:
            resp = await client.post(GENERATE_URL, json=request, headers=_headers())
            resp.raise_for_status()
            created = resp.json()
        except Exception as exc:
            latency = int((time.perf_counter() - started) * 1000)
            if on_call:
                await on_call(request, None, 1, latency, False, str(exc))
            raise MurekaError(f"Mureka 생성 요청 실패: {exc}") from exc

        task_id = str(created.get("id") or created.get("task_id") or "")
        if not task_id:
            latency = int((time.perf_counter() - started) * 1000)
            if on_call:
                await on_call(request, resp.text, 1, latency, False, "task id 없음")
            raise MurekaError(f"Mureka 응답에 작업 id가 없습니다: {resp.text[:300]}")

        # 2) 폴링
        deadline = time.monotonic() + POLL_TIMEOUT_SEC
        last_raw = resp.text

        while time.monotonic() < deadline:
            await asyncio.sleep(POLL_INTERVAL_SEC)
            try:
                q = await client.get(f"{QUERY_URL}/{task_id}", headers=_headers())
                q.raise_for_status()
                data = q.json()
                last_raw = q.text
            except Exception as exc:
                # 폴링 중 일시적 오류는 넘긴다 (다음 주기에 재시도)
                last_raw = str(exc)
                continue

            state = str(data.get("status") or data.get("state") or "").lower()

            if state in FAILED_STATES:
                latency = int((time.perf_counter() - started) * 1000)
                if on_call:
                    await on_call(request, last_raw, 1, latency, False, f"Mureka 상태={state}")
                raise MurekaError(f"Mureka 생성 실패 (상태: {state})")

            if state in SUCCESS_STATES:
                url, duration = _pick_audio(data)
                latency = int((time.perf_counter() - started) * 1000)
                if not url:
                    if on_call:
                        await on_call(request, last_raw, 1, latency, False, "오디오 URL 없음")
                    raise MurekaError(f"Mureka 응답에 오디오 URL이 없습니다: {last_raw[:300]}")
                if on_call:
                    await on_call(request, last_raw, 1, latency, True, None)
                return MurekaResult(audio_url=url, duration_sec=duration, raw=last_raw, task_id=task_id)

        latency = int((time.perf_counter() - started) * 1000)
        if on_call:
            await on_call(request, last_raw, 1, latency, False, "폴링 시간 초과")
        raise MurekaError(f"Mureka 생성이 {POLL_TIMEOUT_SEC}초 안에 끝나지 않았습니다.")


async def download(url: str) -> bytes:
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content

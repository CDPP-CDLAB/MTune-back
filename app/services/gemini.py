"""Gemini 2.5 Flash — 감정 텍스트 → 가사(lyrics_ko) + 스타일 프롬프트(style_en).

· JSON 강제(response_mime_type). 파싱 실패 시 1회 재시도.
· 음절 검증(L3) 실패 시 최대 2회 재생성. 계속 실패해도 진행하고 로그만 남긴다.
  (영어 비율(X4)은 강제하지 않는다 — 억지로 맞추면 X6을 위반한 결과가 나온다)
· crisis_flag=true면 가사를 만들지 않고 그대로 돌려준다 → 호출자가 곡 생성을 중단한다.
· 요청·응답 원본은 study_llm_call에 남긴다 (프롬프트 인젝션 감사).
"""
import json
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import settings
from app.services.prompts import GEMINI_MODEL, SYSTEM_PROMPT

API_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"

MAX_SYLLABLES = 12          # 여유를 두고 12 초과만 리젝트 (문서 §5-1)
MAX_SYLLABLE_RETRIES = 2
MAX_PARSE_RETRIES = 1


@dataclass
class GeminiResult:
    crisis_flag: bool
    title_ko: str
    lyrics_ko: str
    style_en: str
    raw: str
    attempts: int
    syllable_ok: bool


class GeminiError(Exception):
    pass


def count_syllables(line: str) -> int:
    """한글은 1글자 = 1음절. 영어는 모음 그룹 수로 근사 (문서 §5-1의 파이썬 코드 그대로)."""
    hangul = len(re.findall(r"[가-힣]", line))
    eng = 0
    for w in re.findall(r"[A-Za-z']+", line):
        groups = re.findall(r"[aeiouyAEIOUY]+", w)
        n = max(1, len(groups))
        if w.lower().endswith("e") and n > 1:   # silent e 보정
            n -= 1
        eng += n
    return hangul + eng


def validate_syllables(lyrics: str) -> bool:
    for line in lyrics.split("\n"):
        line = line.strip()
        if not line or line.startswith("["):
            continue
        if count_syllables(line) > MAX_SYLLABLES:
            return False
    return True


def build_request(emotion_text: str, vocal: str, genre: str) -> dict[str, Any]:
    user_payload = {
        "participant_text": emotion_text,          # 가공하지 않은 원문 (L7이 작동하려면 필요)
        "vocal_preference": vocal or "female",
        "genre_tag": genre,
    }
    return {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(user_payload, ensure_ascii=False)}]}],
        "generationConfig": {
            "temperature": 0.85,
            "topP": 0.95,
            "maxOutputTokens": 2048,
            "responseMimeType": "application/json",
        },
    }


def _extract_text(data: dict) -> str:
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as exc:
        raise GeminiError(f"Gemini 응답 형식이 예상과 다릅니다: {json.dumps(data)[:500]}") from exc


async def convert(
    emotion_text: str,
    vocal: str,
    genre: str,
    *,
    on_call: Any = None,   # async (request, response_raw, attempt, latency_ms, success, error) -> None
) -> GeminiResult:
    """감정 텍스트 → 가사·스타일. 실패 시 GeminiError."""
    if not settings.GEMINI_API_KEY:
        raise GeminiError("GEMINI_API_KEY가 설정되지 않았습니다.")

    request = build_request(emotion_text, vocal, genre)
    attempt = 0
    last_error: str | None = None

    async with httpx.AsyncClient(timeout=90) as client:
        # 파싱 재시도 + 음절 재생성 재시도를 합쳐서 돈다
        for attempt in range(1, MAX_PARSE_RETRIES + MAX_SYLLABLE_RETRIES + 2):
            started = time.perf_counter()
            try:
                resp = await client.post(
                    API_URL,
                    params={"key": settings.GEMINI_API_KEY},
                    json=request,
                    headers={"Content-Type": "application/json"},
                )
                latency = int((time.perf_counter() - started) * 1000)
                resp.raise_for_status()
                raw_text = _extract_text(resp.json())
            except Exception as exc:
                latency = int((time.perf_counter() - started) * 1000)
                last_error = str(exc)
                if on_call:
                    await on_call(request, None, attempt, latency, False, last_error)
                continue

            try:
                parsed = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                last_error = f"JSON 파싱 실패: {exc}"
                if on_call:
                    await on_call(request, raw_text, attempt, latency, False, last_error)
                continue

            if parsed.get("crisis_flag") is True:
                # 가사를 만들지 않는다. 호출자가 곡 생성을 중단하고 도움 리소스로 보낸다.
                if on_call:
                    await on_call(request, raw_text, attempt, latency, True, None)
                return GeminiResult(True, "", "", "", raw_text, attempt, True)

            lyrics = parsed.get("lyrics_ko") or ""
            style = parsed.get("style_en") or ""
            title = (parsed.get("title_ko") or "")[:40]

            if not lyrics or not style:
                last_error = "lyrics_ko / style_en이 비어 있습니다."
                if on_call:
                    await on_call(request, raw_text, attempt, latency, False, last_error)
                continue

            syllable_ok = validate_syllables(lyrics)
            if not syllable_ok and attempt <= MAX_SYLLABLE_RETRIES:
                last_error = "음절 검증 실패 (12음절 초과 행)"
                if on_call:
                    await on_call(request, raw_text, attempt, latency, False, last_error)
                continue   # 재생성

            # 음절 검증에 계속 실패해도 진행한다 (문서 §5-1). 로그로만 남긴다.
            if on_call:
                await on_call(request, raw_text, attempt, latency, True, None if syllable_ok else "음절 검증 실패(진행)")

            return GeminiResult(False, title, lyrics, style, raw_text, attempt, syllable_ok)

    raise GeminiError(last_error or "Gemini 변환에 실패했습니다.")

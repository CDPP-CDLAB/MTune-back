"""곡 생성 파이프라인 — Gemini 변환 → Mureka 생성 → 오디오 저장.

큐 워커가 이 함수를 부른다. 요청 스레드가 아니므로 **자기 DB 세션을 새로 연다.**

  ① Gemini 2.5 Flash
     · crisis_flag=true → status='blocked_crisis' + crisis_event(source='gemini')
       → 곡을 만들지 않는다. 참가자는 /crisis 도움 리소스 화면으로.
  ② Mureka V8 (동시 1건 큐 안에서)
  ③ mp3를 우리 스토리지로 복사 (Mureka URL은 만료될 수 있다)

모든 외부 호출 원본은 study_llm_call에 남긴다 (프롬프트 인젝션 감사 · 에러 재현).
"""
import logging
from datetime import datetime

from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.models.song import LlmCall, Song
from app.services import gemini, mureka, storage
from app.services.crisis import create_crisis_event
from app.services.prompts import GEMINI_MODEL, MUREKA_MODEL

logger = logging.getLogger(__name__)


async def run(song_id: int) -> None:
    async with SessionLocal() as db:
        song = await db.scalar(select(Song).where(Song.id == song_id))
        if song is None or song.status not in ("pending",):
            return

        song.status = "generating"
        song.gen_started_at = datetime.now(settings.tz)
        await db.commit()

        # ⚠️ 개발 전용 경로 — 키 없이 Active 흐름을 확인하기 위한 가짜 곡.
        #    운영에서는 DEV_FAKE_MUSIC=false여야 한다 (main.py가 기동 시 경고한다).
        if settings.DEV_FAKE_MUSIC:
            await _fake(db, song)
            return

        async def log_call(stage: str):
            async def _on_call(request, response_raw, attempt, latency_ms, success, error):
                db.add(
                    LlmCall(
                        song_id=song_id,
                        stage=stage,
                        provider="google" if stage == "gemini_convert" else "mureka",
                        model=GEMINI_MODEL if stage == "gemini_convert" else MUREKA_MODEL,
                        attempt=attempt,
                        request_payload=request,
                        response_raw=response_raw,
                        is_success=success,
                        error_message=error,
                        latency_ms=latency_ms,
                        called_at=datetime.now(settings.tz),
                    )
                )
                await db.commit()

            return _on_call

        # ① Gemini 변환
        try:
            result = await gemini.convert(
                song.emotion_text or "",
                song.vocal_preference,
                song.genre_tag,
                on_call=await log_call("gemini_convert"),
            )
        except gemini.GeminiError as exc:
            await _fail(db, song, f"가사 변환 실패: {exc}")
            return

        if result.crisis_flag:
            song.crisis_flag = True
            song.status = "blocked_crisis"
            song.gen_completed_at = datetime.now(settings.tz)
            await create_crisis_event(
                db,
                participant_id=song.participant_id,   # 시드곡은 이 경로를 타지 않는다
                source="gemini",
                week=song.week,
                song_id=song.id,
                detail="감정 텍스트에서 위기 신호 탐지 (Gemini crisis_flag)",
            )
            await db.commit()
            logger.warning("crisis_flag로 곡 생성 차단 (song_id=%s)", song_id)
            return

        song.title_ko = result.title_ko
        song.lyrics_ko = result.lyrics_ko
        song.style_en = result.style_en
        await db.commit()

        # ② Mureka 생성 (큐가 동시 1건으로 묶어둔 구간)
        try:
            music = await mureka.generate(
                result.lyrics_ko,
                result.style_en,
                on_call=await log_call("music_generate"),
            )
        except mureka.MurekaError as exc:
            await _fail(db, song, f"곡 생성 실패: {exc}")
            return

        # ③ 오디오를 우리 스토리지로 복사
        try:
            content = await mureka.download(music.audio_url)
            audio_url = storage.save_song(song.id, content)
        except Exception as exc:
            await _fail(db, song, f"오디오 저장 실패: {exc}")
            return

        song.audio_url = audio_url
        song.duration_sec = music.duration_sec or storage.probe_duration_sec(content)
        song.status = "succeeded"
        song.gen_completed_at = datetime.now(settings.tz)
        await db.commit()
        logger.info("곡 생성 완료 (song_id=%s)", song_id)


async def _fake(db, song: Song) -> None:
    """개발 전용: Gemini·Mureka 없이 샘플 오디오로 곡을 완성한 척한다.
    큐·폴링·공유·청취 로그가 실제와 동일하게 돈다. 위기 신호 분기도 키워드로 흉내 낸다."""
    import asyncio
    from pathlib import Path

    await asyncio.sleep(3)   # 생성 대기 화면을 실제처럼 보이게

    text = song.emotion_text or ""
    if any(k in text for k in ("죽고 싶", "자해", "죽어버리")):
        song.crisis_flag = True
        song.status = "blocked_crisis"
        song.gen_completed_at = datetime.now(settings.tz)
        await create_crisis_event(
            db,
            participant_id=song.participant_id,
            source="gemini",
            week=song.week,
            song_id=song.id,
            detail="[DEV_FAKE_MUSIC] 위기 신호 키워드 탐지",
        )
        await db.commit()
        return

    sample = Path(settings.AUDIO_DIR) / "sample.mp3"
    content = sample.read_bytes() if sample.exists() else b"ID3"

    song.title_ko = "식은 커피"
    song.lyrics_ko = (
        "[intro]\n\n[verse]\n오늘도 불이 꺼지지 않아\n시계는 벌써 열두 시 넘어\n"
        "[pre-chorus]\nI don't know where I am\n\n[chorus]\n뭘 위해서 이러고 있나\n"
        "Tell me why, 또 하루가 가\n\n[outro]"
    )
    song.style_en = f"[DEV] Korean lyrics, warm {song.vocal_preference} vocal. {song.genre_tag}."
    song.audio_url = storage.save_song(song.id, content)
    song.duration_sec = 30
    song.status = "succeeded"
    song.gen_completed_at = datetime.now(settings.tz)
    await db.commit()
    logger.warning("[DEV_FAKE_MUSIC] 가짜 곡 생성 (song_id=%s)", song.id)


async def _fail(db, song: Song, message: str) -> None:
    song.status = "failed"
    song.error_message = message[:2000]
    song.gen_completed_at = datetime.now(settings.tz)
    await db.commit()
    logger.error("곡 생성 실패 (song_id=%s): %s", song.id, message)

"""환경변수 로드. API 키는 여기(백엔드)에만 존재한다 — 프론트로 절대 내보내지 않는다."""
from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # DB
    DATABASE_URL: str

    # 외부 API (5단계에서 사용. 골격 단계에서는 비어 있어도 된다)
    GEMINI_API_KEY: str = ""
    MUREKA_API_KEY: str = ""
    MUREKA_CONCURRENCY: int = 1          # Trial 플랜 = 동시 요청 1건

    # 앱
    ADMIN_PASSWORD: str
    SESSION_SECRET: str
    SYNTHETIC_SECRET: str = ""
    AUDIO_DIR: str = "/var/mtune/audio"
    PUBLIC_BASE_URL: str = "http://localhost:8093"
    STUDY_TZ: str = "Asia/Seoul"

    # 쿠키
    SESSION_MAX_AGE: int = 12 * 60 * 60  # 12시간
    COOKIE_SECURE: bool = True           # 로컬 개발(http)에서는 .env로 false

    # 로그인 잠금 (설계 확정값 — 논문 Method에 그대로 들어간다)
    LOGIN_MAX_FAILS: int = 5
    LOGIN_LOCK_MINUTES: int = 10

    # ⚠️ 개발 전용. TRUE면 Gemini·Mureka를 호출하지 않고 가짜 곡을 만든다.
    #    키 없이 Active 흐름(큐·폴링·공유·청취)을 확인하기 위한 것.
    #    **운영에서는 반드시 false여야 한다** (앱 기동 시 경고를 띄운다).
    DEV_FAKE_MUSIC: bool = False

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.STUDY_TZ)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


settings = get_settings()

"""로그인 — 이름 + 전화번호 + 생년월일 + PIN(4자리).

이름·전화·생년월일은 지인·연구팀이 아는 정보라 그것만으로는 남의 응답을 열람할 수 있다.
**PIN이 실질적 접근 통제 장치다.** 5회 연속 실패 → 10분 잠금.

⚠️ 실패 사유를 이벤트로 남길 때 전화번호·이름을 절대 payload에 넣지 않는다.
   ({"reason": "wrong_pin", "fail_count": 5} 수준까지만)
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import verify_pin
from app.models.linking import Identity
from app.models.participant import Participant
from app.services.enrollment import normalize_phone


@dataclass
class LoginFailure:
    reason: str          # 'no_match' | 'wrong_dob' | 'wrong_pin' | 'locked'
    fail_count: int = 0
    locked_until: datetime | None = None


@dataclass
class LoginSuccess:
    participant: Participant


async def authenticate(
    db: AsyncSession, *, name: str, phone: str, date_of_birth: date, pin: str
) -> LoginSuccess | LoginFailure:
    try:
        phone_norm = normalize_phone(phone)
    except Exception:
        return LoginFailure(reason="no_match")

    identity = await db.scalar(select(Identity).where(Identity.phone == phone_norm))
    if identity is None:
        # 존재하지 않는 전화번호 — 어느 항목이 틀렸는지 알려주지 않는다
        return LoginFailure(reason="no_match")

    now = datetime.now(settings.tz)

    # 잠금 확인
    if identity.locked_until and identity.locked_until > now:
        return LoginFailure(reason="locked", fail_count=identity.failed_login_count,
                            locked_until=identity.locked_until)

    # 잠금이 풀렸으면 카운터 초기화
    if identity.locked_until and identity.locked_until <= now:
        identity.locked_until = None
        identity.failed_login_count = 0

    if identity.full_name.strip() != name.strip():
        return await _register_failure(db, identity, "no_match")
    if identity.date_of_birth != date_of_birth:
        return await _register_failure(db, identity, "wrong_dob")
    if not verify_pin(identity.pin_hash, pin):
        return await _register_failure(db, identity, "wrong_pin")

    # 성공 → 카운터 리셋
    identity.failed_login_count = 0
    identity.locked_until = None
    await db.flush()

    participant = await db.scalar(
        select(Participant).where(Participant.participant_id == identity.participant_id)
    )
    if participant is None:
        return LoginFailure(reason="no_match")
    return LoginSuccess(participant=participant)


async def _register_failure(db: AsyncSession, identity: Identity, reason: str) -> LoginFailure:
    identity.failed_login_count += 1
    locked_until = None

    if identity.failed_login_count >= settings.LOGIN_MAX_FAILS:
        locked_until = datetime.now(settings.tz) + timedelta(minutes=settings.LOGIN_LOCK_MINUTES)
        identity.locked_until = locked_until

    await db.flush()
    return LoginFailure(
        reason=reason,
        fail_count=identity.failed_login_count,
        locked_until=locked_until,
    )

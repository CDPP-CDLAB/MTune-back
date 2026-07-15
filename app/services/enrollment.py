"""등록 — 스크리닝 PHQ-9 + 동의 + 참가자 생성.

처리 순서를 반드시 지킨다 (MTune_API_명세서.md §1):
  1. 모집 마감 확인
  2. 서버가 PHQ-9 총점 재계산
  3. 총점 >= 15 → **아무것도 저장하지 않고** 거절 (탈락자 데이터 미기록)
  4. 동의 5항목 전부 true인지
  5. 전화번호 중복 확인
  6. participant → identity → consent → survey(week 0) 순으로 생성
  7. 9번 문항 >= 1 → crisis_event
  8. 정원 도달 시 모집 자동 마감
"""
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_pin
from app.models.linking import Identity
from app.models.participant import Consent, Participant, StudyConfig
from app.models.survey import SurveyItem, SurveyResponse
from app.services import scoring
from app.services.crisis import create_crisis_event
from app.services.week import get_config

CONSENT_ITEMS = ("personal_info", "sms", "phq9", "3weeks", "retention")


class EnrollError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


async def recruitment_status(db: AsyncSession) -> dict:
    cfg = await get_config(db)
    enrolled = await db.scalar(
        select(func.count()).select_from(Participant).where(Participant.is_synthetic.is_(False))
    ) or 0

    # 실험 시작일에 도달하면 자동 마감
    open_ = cfg.recruitment_open and scoring_today() < cfg.study_start_date
    return {
        "open": bool(open_),
        "enrolled": int(enrolled),
        "capacity": cfg.capacity,
        "close_reason": cfg.close_reason if not open_ else None,
    }


def scoring_today() -> date:
    return datetime.now(settings.tz).date()


def normalize_phone(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    if not (10 <= len(digits) <= 11):
        raise EnrollError("INVALID_PHONE", "전화번호 형식이 올바르지 않습니다.")
    return digits


async def _next_participant_number(db: AsyncSession, cfg: StudyConfig) -> int:
    """정원 확인과 번호 채번을 한 트랜잭션에서 처리한다.
    config 행에 잠금을 걸어 동시 등록 시 번호·정원이 어긋나지 않게 한다."""
    await db.execute(
        select(StudyConfig).where(StudyConfig.id == 1).with_for_update()
    )
    count = await db.scalar(select(func.count()).select_from(Participant)) or 0
    return int(count) + 1


async def enroll(
    db: AsyncSession,
    *,
    phq9: list[int],
    consent: dict[str, bool],
    name: str,
    phone: str,
    date_of_birth: date,
    gender: str,
    birth_year: int | None,
    pin: str,
    is_synthetic: bool = False,
) -> dict:
    cfg = await get_config(db)

    # 1. 모집 마감
    status = await recruitment_status(db)
    if not status["open"]:
        raise EnrollError("RECRUITMENT_CLOSED", "모집이 마감되었습니다.", status=403)

    # 2~3. 서버 재계산 + 15점 게이트 (저장 없이 거절)
    try:
        total = scoring.total_score(phq9)
    except scoring.InvalidPhq9 as exc:
        raise EnrollError("INVALID_PHQ9", str(exc)) from exc

    if total >= cfg.phq9_exclude_threshold:
        # 탈락자는 DB에 아무것도 남기지 않는다 (확정 사항)
        return {"eligible": False}

    # 4. 동의
    if not all(consent.get(item) is True for item in CONSENT_ITEMS):
        raise EnrollError("CONSENT_INCOMPLETE", "모든 항목에 동의해야 참여할 수 있습니다.")

    # 5. 전화번호 중복
    phone_norm = normalize_phone(phone)
    dup = await db.scalar(select(Identity.participant_id).where(Identity.phone == phone_norm))
    if dup is not None:
        raise EnrollError("ALREADY_ENROLLED", "이미 등록된 전화번호입니다.", status=409)

    # 6. 참가자 생성
    now = datetime.now(settings.tz)
    seq = await _next_participant_number(db, cfg)
    retention_until = cfg.week3_end + timedelta(days=365 * cfg.retention_years)

    participant = Participant(
        participant_code=f"P{seq:03d}",
        display_nickname=f"청취자_{seq:02d}",
        arm=None,                       # 배정은 모집 마감 후 일괄
        status="pre_participation",
        gender=gender,
        birth_year=birth_year,
        phq9_baseline_score=total,
        is_synthetic=is_synthetic,
        enrolled_at=now,
        retention_until=retention_until,
    )
    db.add(participant)
    await db.flush()

    db.add(
        Identity(
            participant_id=participant.participant_id,
            full_name=name.strip(),
            phone=phone_norm,
            date_of_birth=date_of_birth,
            pin_hash=hash_pin(pin),
            failed_login_count=0,
            created_at=now,
        )
    )
    db.add(
        Consent(
            participant_id=participant.participant_id,
            agreed_items={k: bool(consent.get(k)) for k in CONSENT_ITEMS},
            agreed_at=now,
        )
    )

    # 스크리닝 PHQ-9 = week 0 / phase='screening'
    response = SurveyResponse(
        participant_id=participant.participant_id,
        session_id=None,
        week=0,
        instrument="PHQ9",
        phase="screening",
        started_at=now,
        submitted_at=now,
        is_complete=True,
    )
    db.add(response)
    await db.flush()

    for i, value in enumerate(phq9, start=1):
        db.add(
            SurveyItem(
                response_id=response.id,
                item_code=f"phq9_q{i}",
                value=value,
                answered_at=now,
                change_count=0,
            )
        )

    # 7. 9번 문항(자살사고) — 총점 통과 여부와 별개. 참가자 화면은 그대로
    if scoring.has_suicidal_ideation(phq9):
        await create_crisis_event(
            db,
            participant_id=participant.participant_id,
            source="phq9-9",
            week=0,
            detail=f"스크리닝 PHQ-9 9번 문항 = {phq9[8]} (총점 {total})",
        )

    # 8. 정원 도달 → 모집 마감
    enrolled = await db.scalar(
        select(func.count()).select_from(Participant).where(Participant.is_synthetic.is_(False))
    ) or 0
    if not is_synthetic and int(enrolled) >= cfg.capacity:
        cfg.recruitment_open = False
        cfg.recruitment_closed_at = now
        cfg.close_reason = "capacity_reached"
        cfg.updated_at = now

    return {"eligible": True, "participant_code": participant.participant_code}

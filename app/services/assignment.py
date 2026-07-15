"""arm 배정 — PHQ-9 baseline 점수로 두 군의 우울 수준을 맞춘다 (stratified pair matching).

단순 무작위로 20명을 나누면 소표본에서 한쪽에 우울이 심한 사람이 몰릴 수 있다.
그래서:
  ① PHQ-9 총점으로 정렬
  ② 위에서부터 2명씩 짝을 짓는다 (점수가 가장 비슷한 두 사람)
  ③ **각 짝 안에서 무작위로** 한 명은 Active, 다른 한 명은 Receptive
  → 두 군의 baseline 평균이 구조적으로 맞춰지면서 무작위성도 유지된다.

홀수 인원이면 마지막 1명은 그냥 무작위 배정한다.
재배정은 금지한다 (이미 배정된 참가자가 있으면 거절) — 무작위성이 훼손된다.
"""
import random
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.participant import Participant


@dataclass
class AssignmentRow:
    participant_id: int
    participant_code: str
    phq9_baseline_score: int
    arm: str


class AssignmentError(Exception):
    pass


async def preview(db: AsyncSession, seed: int | None = None) -> list[AssignmentRow]:
    """저장하지 않고 배정 결과만 만들어 본다."""
    already = await db.scalar(
        select(Participant.participant_id).where(Participant.arm.is_not(None))
    )
    if already is not None:
        raise AssignmentError("이미 배정된 참가자가 있습니다. 재배정은 허용하지 않습니다.")

    people = (
        await db.scalars(
            select(Participant)
            .where(
                Participant.status == "pre_participation",
                Participant.is_synthetic.is_(False),
            )
            .order_by(Participant.phq9_baseline_score, Participant.participant_id)
        )
    ).all()

    if not people:
        raise AssignmentError("배정할 참가자가 없습니다.")

    rng = random.Random(seed)
    rows: list[AssignmentRow] = []

    for i in range(0, len(people), 2):
        pair = people[i : i + 2]
        if len(pair) == 2:
            arms = ["active", "receptive"]
            rng.shuffle(arms)                       # 짝 안에서 무작위
        else:
            arms = [rng.choice(["active", "receptive"])]   # 홀수 잔여 1명

        for person, arm in zip(pair, arms):
            rows.append(
                AssignmentRow(
                    participant_id=person.participant_id,
                    participant_code=person.participant_code,
                    phq9_baseline_score=person.phq9_baseline_score,
                    arm=arm,
                )
            )

    return rows


async def commit(db: AsyncSession, rows: list[AssignmentRow]) -> int:
    now = datetime.now(settings.tz)
    count = 0

    for row in rows:
        person = await db.scalar(
            select(Participant).where(Participant.participant_id == row.participant_id)
        )
        if person is None or person.arm is not None:
            continue
        person.arm = row.arm
        person.assigned_at = now
        person.status = "in_progress"
        count += 1

    await db.flush()
    return count

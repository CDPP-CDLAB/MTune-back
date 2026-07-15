"""모집 · 등록 — 스크리닝 PHQ-9 + 동의 + 참가자 생성 (단일 POST)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.schemas.enroll import EnrollIn, EnrollOut, RecruitmentStatusOut
from app.services import enrollment

router = APIRouter(prefix="/api/enroll", tags=["enroll"])


@router.get("/status", response_model=RecruitmentStatusOut)
async def get_status(db: AsyncSession = Depends(get_db)) -> RecruitmentStatusOut:
    return RecruitmentStatusOut(**await enrollment.recruitment_status(db))


@router.post("", response_model=EnrollOut)
async def post_enroll(body: EnrollIn, db: AsyncSession = Depends(get_db)) -> EnrollOut:
    is_synthetic = bool(
        settings.SYNTHETIC_SECRET
        and body.synthetic_token
        and body.synthetic_token == settings.SYNTHETIC_SECRET
    )

    try:
        result = await enrollment.enroll(
            db,
            phq9=body.phq9,
            consent=body.consent.model_dump(by_alias=True),
            name=body.name,
            phone=body.phone,
            date_of_birth=body.date_of_birth,
            gender=body.gender,
            birth_year=body.birth_year or body.date_of_birth.year,
            pin=body.pin,
            is_synthetic=is_synthetic,
        )
    except enrollment.EnrollError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    return EnrollOut(**result)

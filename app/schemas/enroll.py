from datetime import date

from pydantic import BaseModel, Field, field_validator

GENDERS = ("male", "female", "prefer_not_to_say")


class RecruitmentStatusOut(BaseModel):
    open: bool
    enrolled: int
    capacity: int
    close_reason: str | None = None


class ConsentIn(BaseModel):
    personal_info: bool
    sms: bool
    phq9: bool
    three_weeks: bool = Field(alias="3weeks")
    retention: bool

    model_config = {"populate_by_name": True}


class EnrollIn(BaseModel):
    phq9: list[int] = Field(min_length=9, max_length=9)
    consent: ConsentIn
    name: str = Field(min_length=1, max_length=30)
    phone: str = Field(min_length=9, max_length=20)
    date_of_birth: date
    gender: str
    birth_year: int | None = Field(default=None, ge=1940, le=2010)
    pin: str = Field(min_length=4, max_length=4)
    synthetic_token: str | None = None

    @field_validator("phq9")
    @classmethod
    def _phq9_range(cls, v: list[int]) -> list[int]:
        if any(not (0 <= x <= 3) for x in v):
            raise ValueError("PHQ-9 문항 값은 0~3이어야 합니다.")
        return v

    @field_validator("gender")
    @classmethod
    def _gender(cls, v: str) -> str:
        if v not in GENDERS:
            raise ValueError(f"gender는 {GENDERS} 중 하나여야 합니다.")
        return v

    @field_validator("pin")
    @classmethod
    def _pin_digits(cls, v: str) -> str:
        if not v.isdigit():
            raise ValueError("PIN은 숫자 4자리여야 합니다.")
        return v


class EnrollOut(BaseModel):
    """탈락(eligible=False) 시 총점을 돌려주지 않는다 — 탈락자 데이터는 기록하지 않는다."""

    eligible: bool
    participant_code: str | None = None

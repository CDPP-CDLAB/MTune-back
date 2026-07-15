"""PHQ-9 채점 — **서버가 9문항 원본으로 재계산한다.** 프론트 계산은 UX용 게이팅일 뿐이다.

· 총점 >= phq9_exclude_threshold(15) → 참가자를 생성하지 않고 아무것도 저장하지 않는다.
  (탈락자 수·점수 모두 기록하지 않기로 확정됨)
· 9번 문항(자살사고) >= 1 → crisis_event. 총점 통과 여부와는 **별개**다.
"""
PHQ9_ITEM_COUNT = 9
PHQ9_MIN, PHQ9_MAX = 0, 3
PHQ9_Q9_INDEX = 8   # 0-based


class InvalidPhq9(ValueError):
    pass


def validate_phq9(answers: list[int]) -> None:
    if len(answers) != PHQ9_ITEM_COUNT:
        raise InvalidPhq9(f"PHQ-9는 {PHQ9_ITEM_COUNT}문항이어야 한다 (받은 값: {len(answers)})")
    for i, v in enumerate(answers, start=1):
        if not isinstance(v, int) or not (PHQ9_MIN <= v <= PHQ9_MAX):
            raise InvalidPhq9(f"phq9_q{i}의 값이 범위를 벗어났다: {v}")


def total_score(answers: list[int]) -> int:
    validate_phq9(answers)
    return sum(answers)


def is_excluded(answers: list[int], threshold: int) -> bool:
    """총점 >= threshold(기본 15) → 연구 대상 범위를 벗어남 → 전문 도움 안내."""
    return total_score(answers) >= threshold


def has_suicidal_ideation(answers: list[int]) -> bool:
    """9번 문항 >= 1 → crisis_event(source='phq9-9'). 참가자 화면 흐름은 그대로 둔다."""
    validate_phq9(answers)
    return answers[PHQ9_Q9_INDEX] >= 1

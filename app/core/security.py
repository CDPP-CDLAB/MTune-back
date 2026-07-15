"""PIN 해시(argon2id) + 서명된 세션 쿠키.

· PIN은 복호화 불가. 이름·전화·생년월일은 지인·연구팀이 다 아는 정보라
  PIN이 유일한 실질적 접근 통제 장치다.
· 쿠키는 서명만 한다(암호화 아님). 안에 개인정보를 넣지 않는다 —
  participant_id / week / session_id / is_synthetic 뿐.
"""
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.core.config import settings

_ph = PasswordHasher()

PARTICIPANT_COOKIE = "mt_session"
ADMIN_COOKIE = "mt_admin"


def hash_pin(pin: str) -> str:
    return _ph.hash(pin)


def verify_pin(pin_hash: str, pin: str) -> bool:
    try:
        _ph.verify(pin_hash, pin)
        return True
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _serializer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.SESSION_SECRET, salt=salt)


def sign_session(payload: dict[str, Any], salt: str = "participant") -> str:
    return _serializer(salt).dumps(payload)


def load_session(token: str, salt: str = "participant") -> dict[str, Any] | None:
    try:
        data = _serializer(salt).loads(token, max_age=settings.SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    return data if isinstance(data, dict) else None

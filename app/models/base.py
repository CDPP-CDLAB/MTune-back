from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """모든 ORM 모델의 베이스. 테이블은 schema.sql이 만든 것을 그대로 매핑한다
    (create_all을 쓰지 않는다 — 진실의 출처는 schema.sql)."""

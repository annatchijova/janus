"""
SQLAlchemy base and shared column types.

INVARIANT: No Float columns anywhere. Use Numeric(precision=28, scale=10)
for all scores. Python side: always Decimal, never float.
"""
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import MetaData

# Consistent naming conventions for Alembic migrations
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)

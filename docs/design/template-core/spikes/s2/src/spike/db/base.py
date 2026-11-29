"""Declarative base shared by every module's ORM rows."""

from collections.abc import Mapping
from datetime import datetime
from typing import ClassVar

from sqlalchemy import DateTime, MetaData
from sqlalchemy.orm import DeclarativeBase, MappedAsDataclass
from sqlalchemy.types import TypeEngine

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(MappedAsDataclass, DeclarativeBase):
    """Base class for ORM rows; Alembic autogenerates from its metadata.

    MappedAsDataclass gives every row a typed ``__init__``, so pyrefly checks constructor calls.
    """

    metadata: ClassVar[MetaData] = MetaData(naming_convention=NAMING_CONVENTION)
    # Every timestamp is timezone-aware (timestamptz).
    type_annotation_map: ClassVar[Mapping[object, TypeEngine[datetime]]] = {
        datetime: DateTime(timezone=True)
    }

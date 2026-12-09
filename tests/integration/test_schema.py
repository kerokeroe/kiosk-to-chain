import pytest
from sqlalchemy import text

from app import models  # noqa: F401  (registers the tables)
from app.db import Base, StaleSchemaError, check_schema, make_engine


def test_current_schema_passes():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    check_schema(engine, Base.metadata)


def test_old_database_fails_with_a_plain_message(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'old.db'}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:  # an older version had no accuracy columns
        conn.execute(text("ALTER TABLE adaptation_params DROP COLUMN acc_days"))
    with pytest.raises(StaleSchemaError, match=r"старой версией.*adaptation_params\.acc_days.*Удалите файл базы"):
        check_schema(engine, Base.metadata)

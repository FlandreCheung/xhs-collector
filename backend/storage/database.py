from pathlib import Path

from sqlalchemy import URL, event, inspect
from sqlmodel import SQLModel, create_engine

from .models import Candidate, Task


def open_database(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        URL.create("sqlite", database=str(path)),
        connect_args={"check_same_thread": False},
    )
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    SQLModel.metadata.create_all(engine, tables=[Task.__table__, Candidate.__table__])
    with engine.begin() as connection:
        columns = {column["name"] for column in inspect(connection).get_columns("tasks")}
        if "mode" not in columns:
            connection.exec_driver_sql("ALTER TABLE tasks ADD COLUMN mode TEXT NOT NULL DEFAULT 'simulation'")
        if "candidate_count" not in columns:
            connection.exec_driver_sql("ALTER TABLE tasks ADD COLUMN candidate_count INTEGER NOT NULL DEFAULT 0")
    return engine

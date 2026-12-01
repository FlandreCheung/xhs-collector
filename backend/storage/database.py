from pathlib import Path

from sqlalchemy import URL
from sqlmodel import SQLModel, create_engine

from .models import Task  # Registers the table with SQLModel metadata.


def open_database(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        URL.create("sqlite", database=str(path)),
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(engine, tables=[Task.__table__])
    return engine

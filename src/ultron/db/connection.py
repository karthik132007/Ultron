from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from ultron.config import get_ultron_home

DB_PATH = get_ultron_home() / "db.db"

engine = create_engine(
    f"sqlite:///{DB_PATH}",
    # 15s gives ordinary reads headroom; it does not wait indefinitely.
    connect_args={"check_same_thread": False, "timeout": 15},
)

SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass
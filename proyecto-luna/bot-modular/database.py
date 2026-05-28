"""Configuración de la base de datos y modelos para el bot."""

from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Float, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from config import DATABASE_URL

# Crea el motor de SQLAlchemy para SQLite.
engine = create_engine(
    DATABASE_URL,
    future=True,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)
Base = declarative_base()


class Prestige(Base):
    """Tabla para registrar puntos de prestigio y última actividad."""
    __tablename__ = "prestige"

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)
    user_id = Column(BigInteger, nullable=False)
    points = Column(Float, default=0.0, nullable=False)
    last_message_at = Column(DateTime, nullable=True)
    reason = Column(String(255), nullable=True)


class MemberActivity(Base):
    """Tabla para guardar la última fecha de mensaje de cada miembro."""
    __tablename__ = "member_activity"

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)
    user_id = Column(BigInteger, nullable=False)
    last_active = Column(DateTime, default=datetime.utcnow, nullable=False)


def init_db() -> None:
    """Crea las tablas necesarias en la base de datos si no existen."""
    Base.metadata.create_all(engine)

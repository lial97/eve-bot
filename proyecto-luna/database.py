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


class GuildConfig(Base):
    """Tabla para guardar configuración por servidor (guild)."""
    __tablename__ = "guild_config"

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False, unique=True)
    welcome_channel = Column(BigInteger, nullable=True)
    mod_logs_channel = Column(BigInteger, nullable=True)
    verification_channel = Column(BigInteger, nullable=True)
    killmails_channel = Column(BigInteger, nullable=True)
    announcements_channel = Column(BigInteger, nullable=True)
    config_logs_channel = Column(BigInteger, nullable=True)
    role_verified = Column(BigInteger, nullable=True)
    role_not_verified = Column(BigInteger, nullable=True)
    role_inactive = Column(BigInteger, nullable=True)
    role_new_account = Column(BigInteger, nullable=True)


def get_or_create_guild_config(guild_id: int) -> GuildConfig:
    """Recupera o crea la configuración para un guild específico."""
    with SessionLocal() as session:
        config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
        if config is None:
            config = GuildConfig(guild_id=guild_id)
            session.add(config)
            session.commit()
            session.refresh(config)
        return config


def update_guild_config(guild_id: int, **kwargs) -> GuildConfig:
    """Actualiza los campos de configuración de un guild y devuelve el registro."""
    with SessionLocal() as session:
        config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
        if config is None:
            config = GuildConfig(guild_id=guild_id)
            session.add(config)

        for key, value in kwargs.items():
            if hasattr(config, key):
                setattr(config, key, value)

        session.commit()
        session.refresh(config)
        return config


def init_db() -> None:
    """Crea las tablas necesarias en la base de datos si no existen."""
    Base.metadata.create_all(engine)

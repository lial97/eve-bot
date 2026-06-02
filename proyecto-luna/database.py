"""Configuración de la base de datos y modelos para el bot."""

from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Float, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from config import DATABASE_URL

# create_engine conecta SQLAlchemy con el archivo SQLite definido en config.py
# future=True activa el modo 2.0 de SQLAlchemy (más moderno y estable)
# check_same_thread=False permite que asyncio use la misma conexión desde distintos hilos
engine = create_engine(
    DATABASE_URL,
    future=True,
    connect_args={"check_same_thread": False},
)

# SessionLocal es la fábrica de sesiones: cada operación a la DB abre y cierra una sesión
# expire_on_commit=False evita que los objetos queden inútiles después de un commit
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)

# Base es la clase padre de todos los modelos (tablas)
# Cada clase que herede de Base se convierte en una tabla al llamar init_db()
Base = declarative_base()


# ----------------------------------------------------------------
#  MODELOS (cada clase = una tabla en la base de datos)
# ----------------------------------------------------------------

class Prestige(Base):
    """
    Tabla: prestige
    Registra los puntos de prestigio de cada miembro por servidor.
    Un usuario puede tener entrada en varios guilds (guild_id los separa).
    Si los puntos llegan a -10, el cog de prestigio ejecuta el auto-ban.
    """
    __tablename__ = "prestige"

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)       # ID del servidor de Discord
    user_id = Column(BigInteger, nullable=False)        # ID del usuario de Discord
    points = Column(Float, default=0.0, nullable=False) # Puntos actuales (puede ser negativo)
    last_message_at = Column(DateTime, nullable=True)   # Última vez que subió prestigio por mensaje
    reason = Column(String(255), nullable=True)         # Motivo del último cambio de puntos


class MemberActivity(Base):
    """
    Tabla: member_activity
    Guarda la fecha del último mensaje de cada miembro.
    La usa cogs/roles.py para detectar inactividad de +90 días
    y asignar automáticamente el rol 'Inactivo'.
    """
    __tablename__ = "member_activity"

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)
    user_id = Column(BigInteger, nullable=False)
    # datetime.utcnow como default se ejecuta al crear la fila, no al definir la clase
    last_active = Column(DateTime, default=datetime.utcnow, nullable=False)


class GuildConfig(Base):
    """
    Tabla: guild_config
    Almacena la configuración de canales y roles por servidor.
    Alternativa dinámica al .env: permite que cada guild tenga su propia config
    sin reiniciar el bot. Se consulta con get_or_create_guild_config(guild_id).
    Todos los campos son nullable porque la config se completa de forma progresiva.
    """
    __tablename__ = "guild_config"

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False, unique=True)  # Un registro por servidor

    # Canales
    welcome_channel = Column(BigInteger, nullable=True)         # Bienvenida a nuevos miembros
    mod_logs_channel = Column(BigInteger, nullable=True)        # Logs de acciones de moderación
    verification_channel = Column(BigInteger, nullable=True)    # Canal para verificar miembros
    killmails_channel = Column(BigInteger, nullable=True)       # Notificaciones de muertes en EVE
    announcements_channel = Column(BigInteger, nullable=True)   # Anuncios y noticias de EVE
    config_logs_channel = Column(BigInteger, nullable=True)     # Logs de cambios de configuración

    # Roles
    role_verified = Column(BigInteger, nullable=True)           # Miembro verificado (acceso completo)
    role_not_verified = Column(BigInteger, nullable=True)       # Pendiente de verificación (acceso limitado)
    role_inactive = Column(BigInteger, nullable=True)           # Asignado tras +90 días sin actividad
    role_new_account = Column(BigInteger, nullable=True)        # Cuenta con menos de N días de antigüedad


# ----------------------------------------------------------------
#  FUNCIONES DE ACCESO A LA BASE DE DATOS
# ----------------------------------------------------------------

def get_or_create_guild_config(guild_id: int) -> GuildConfig:
    """
    Devuelve la config del servidor. Si no existe aún, la crea con valores nulos.
    Usar esta función siempre que se necesite leer la config de un guild,
    para garantizar que siempre existe un registro antes de consultarlo.
    """
    with SessionLocal() as session:
        config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
        if config is None:
            config = GuildConfig(guild_id=guild_id)
            session.add(config)
            session.commit()
            # refresh actualiza el objeto con los valores generados por la DB (ej: id)
            session.refresh(config)
        return config


def update_guild_config(guild_id: int, **kwargs) -> GuildConfig:
    """
    Actualiza uno o más campos de la config de un guild.
    Uso: update_guild_config(guild_id, welcome_channel=123, role_verified=456)
    Si el guild no tiene config todavía, la crea automáticamente.
    Ignora silenciosamente las claves que no existan como columna en el modelo.
    """
    with SessionLocal() as session:
        config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
        if config is None:
            config = GuildConfig(guild_id=guild_id)
            session.add(config)

        for key, value in kwargs.items():
            # hasattr evita errores si alguien pasa una clave que no existe en el modelo
            if hasattr(config, key):
                setattr(config, key, value)

        session.commit()
        session.refresh(config)
        return config


def init_db() -> None:
    """
    Crea todas las tablas definidas en este archivo si aún no existen.
    Es seguro llamarla cada vez que arranca el bot: no sobreescribe datos existentes.
    Se llama desde main.py antes de cargar los cogs.
    Para agregar una tabla nueva: define la clase aquí y vuelve a correr el bot.
    """
    Base.metadata.create_all(engine)

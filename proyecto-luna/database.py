"""Configuración de la base de datos y modelos para el bot."""

import logging
from collections import OrderedDict
from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Float, Integer, String, UniqueConstraint, create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import declarative_base, sessionmaker

from config import DATABASE_URL

logger = logging.getLogger(__name__)

# create_engine conecta SQLAlchemy con el archivo SQLite definido en config.py
# future=True activa el modo 2.0 de SQLAlchemy (más moderno y estable)
# check_same_thread=False permite que cada llamada vía asyncio.to_thread use su
# propio hilo del pool de ejecutores (todas las funciones de este módulo se
# invocan desde los cogs con `await asyncio.to_thread(...)` para no bloquear el
# event loop; ver bitácora del 2026-07-21).
engine = create_engine(
    DATABASE_URL,
    future=True,
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    """SQLite por defecto solo permite UN escritor a la vez y falla rápido
    (`database is locked`) si dos hilos intentan escribir al mismo tiempo. Antes
    esto casi nunca importaba porque las llamadas a la DB corrían serializadas
    en el único hilo del event loop; ahora que corren en el pool de hilos de
    asyncio.to_thread, dos comandos pueden golpear la DB en paralelo de verdad.
    WAL permite lectores concurrentes mientras se escribe, y busy_timeout hace
    que un escritor en conflicto espere unos segundos y reintente en vez de
    fallar al instante.
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()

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
    admin_logs_channel = Column(BigInteger, nullable=True)      # Logs detallados para administradores
    social_channel = Column(BigInteger, nullable=True)          # Alertas Twitch / YouTube / Kick
    social_role = Column(BigInteger, nullable=True)             # Rol a mencionar en plantillas ({rol})
    
    # Bienvenida personalizada
    welcome_message = Column(String(2000), nullable=True)       # Mensaje personalizado
    welcome_enabled = Column(Integer, default=0)                # 1 para activado, 0 para desactivado
    
    # AutoModeración (Puntuación)
    automod_enabled = Column(Integer, default=0)                # 1 para activado, 0 para desactivado
    automod_threshold_warn = Column(Integer, default=21)        # Umbral para advertencia
    automod_threshold_delete = Column(Integer, default=41)      # Umbral para borrar mensaje
    automod_threshold_timeout = Column(Integer, default=61)     # Umbral para timeout
    automod_timeout_duration = Column(Integer, default=10)      # Duración del timeout en minutos
    
    # Puntajes de AutoModeración
    automod_score_new_account = Column(Integer, default=30)
    automod_score_shortener = Column(Integer, default=40)
    automod_score_unknown_domain = Column(Integer, default=15)
    automod_score_blacklist_domain = Column(Integer, default=50)
    automod_score_scam_words = Column(Integer, default=25)
    automod_score_mass_ping = Column(Integer, default=20)
    automod_score_multiple_urls = Column(Integer, default=15)
    automod_score_spam_pattern = Column(Integer, default=10)
    automod_score_duplicate = Column(Integer, default=45)
    automod_score_burst = Column(Integer, default=25)
    # >= 3 canales distintos en 30s por el mismo usuario: casi nunca lo hace un
    # humano, es la firma de una cuenta comprometida o un self-bot reenviando
    # el mismo scam por todo el servidor. Score alto por defecto para que por
    # sí sola cruce automod_threshold_timeout (61) y corte el spam de inmediato.
    automod_score_channel_spray = Column(Integer, default=70)

    # Configuración de zKillboard
    zkill_min_value = Column(Float, default=0.0)                # Valor mínimo en ISK para notificar
    zkill_show_losses = Column(Integer, default=1)              # 1 para mostrar pérdidas, 0 para no
    zkill_show_kills = Column(Integer, default=1)               # 1 para mostrar kills, 0 para no

    # Roles
    role_verified = Column(BigInteger, nullable=True)           # Miembro verificado (acceso completo)
    role_not_verified = Column(BigInteger, nullable=True)       # Pendiente de verificación (acceso limitado)
    role_inactive = Column(BigInteger, nullable=True)           # Asignado tras +90 días sin actividad
    role_new_account = Column(BigInteger, nullable=True)        # Cuenta con menos de N días de antigüedad
    role_auto_assign = Column(BigInteger, nullable=True)        # Rol asignado automáticamente al entrar

    # Sistema de prestigio
    prestige_enabled = Column(Integer, default=0)               # 1 para activado, 0 para desactivado (por servidor)

    created_at = Column(DateTime, default=datetime.utcnow)      # Fecha de creación de la config
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow) # Última actualización


class GuildModule(Base):
    """
    Tabla: guild_modules
    Estado de activación de cada módulo por servidor.
    Permite que un módulo esté cargado globalmente (en modules.json)
    pero desactivado para un servidor específico.
    """
    __tablename__ = "guild_modules"
    __table_args__ = (
        UniqueConstraint("guild_id", "module_name", name="uq_guild_module"),
    )

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)
    module_name = Column(String(50), nullable=False)
    enabled = Column(Integer, default=1)  # 1 para activado, 0 para desactivado


class Warning(Base):
    """
    Tabla: warnings
    Registra las advertencias dadas a los usuarios.
    """
    __tablename__ = "warnings"

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)
    user_id = Column(BigInteger, nullable=False)
    moderator_id = Column(BigInteger, nullable=False)
    reason = Column(String(500), nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False)


class ZkillWatchlist(Base):
    """
    Tabla: zkill_watchlist
    Entidades (personajes, corporaciones, alianzas) a monitorear en cada servidor.
    """
    __tablename__ = "zkill_watchlist"

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)
    entity_id = Column(BigInteger, nullable=False)
    entity_type = Column(String(20), nullable=False)  # 'character', 'corporation', 'alliance'
    entity_name = Column(String(255), nullable=True)  # Nombre guardado para mostrar en listas


class AutoModList(Base):
    """
    Tabla: automod_list
    Listas blancas, negras y palabras de scam por servidor.
    """
    __tablename__ = "automod_list"

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)
    list_type = Column(String(20), nullable=False)  # 'whitelist', 'blacklist', 'scam_word'
    item = Column(String(255), nullable=False)


class SocialSubscription(Base):
    """
    Tabla: social_subscriptions
    Cuentas Twitch / YouTube / Kick a vigilar por servidor.
    external_id es estable (Helix user_id, UC…, Kick broadcaster_user_id).
    """
    __tablename__ = "social_subscriptions"
    __table_args__ = (
        UniqueConstraint("guild_id", "platform", "external_id", name="uq_social_sub"),
    )

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)
    platform = Column(String(20), nullable=False)  # twitch | youtube | kick
    external_id = Column(String(64), nullable=False)
    display_name = Column(String(255), nullable=True)
    login_or_slug = Column(String(255), nullable=True)  # nick/slug para URLs de embeds
    # Plantilla del aviso; NULL = plantilla por defecto de la plataforma.
    # Variables: {rol} {nombre} {plataforma} {url} {juego}
    custom_message = Column(String(500), nullable=True)


class SocialSeen(Base):
    """
    Tabla: social_seen
    Eventos ya anunciados (o marcados en seed) para no spamear al reiniciar.
    event_id ej.: stream:123, video:abc, kick_stream:uuid
    """
    __tablename__ = "social_seen"
    __table_args__ = (
        UniqueConstraint("guild_id", "platform", "event_id", name="uq_social_seen"),
    )

    id = Column(Integer, primary_key=True)
    guild_id = Column(BigInteger, nullable=False)
    platform = Column(String(20), nullable=False)
    event_id = Column(String(128), nullable=False)
    seen_at = Column(DateTime, default=datetime.utcnow, nullable=False)


# Límite de suscripciones por plataforma y por guild (módulo social).
SOCIAL_MAX_PER_PLATFORM = 5


# ----------------------------------------------------------------
#  FUNCIONES DE ACCESO A LA BASE DE DATOS
# ----------------------------------------------------------------

# Caché manual (no @lru_cache) para poder invalidar UN solo guild al escribir
# en vez de vaciar la config de todos los servidores en cada update_guild_config
# (con @lru_cache, cache_clear() no distingue por clave). OrderedDict +
# move_to_end implementa LRU real con eviction acotada, igual que lru_cache.
#
# IMPORTANTE: los objetos que viven acá son instancias de GuildConfig
# desprendidas de su sesión (session.expunge). Nunca mutar sus atributos
# directamente (`config.campo = valor`) — los cambios SIEMPRE deben pasar por
# update_guild_config(), que escribe en la DB y solo entonces invalida (o
# reemplaza) la entrada de este caché. Mutar el objeto cacheado a mano lo
# dejaría desincronizado de la DB sin que nada lo detecte.
_guild_config_cache: "OrderedDict[int, GuildConfig]" = OrderedDict()
_GUILD_CONFIG_CACHE_MAXSIZE = 128


def _cache_guild_config(guild_id: int, config: GuildConfig) -> None:
    _guild_config_cache[guild_id] = config
    _guild_config_cache.move_to_end(guild_id)
    if len(_guild_config_cache) > _GUILD_CONFIG_CACHE_MAXSIZE:
        _guild_config_cache.popitem(last=False)  # descarta el usado menos recientemente


def get_or_create_guild_config(guild_id: int) -> GuildConfig:
    """
    Devuelve la config del servidor. Si no existe aún, la crea con valores nulos.
    Implementa caché para evitar saturar la base de datos en eventos frecuentes.
    Ver advertencia sobre mutabilidad en el comentario de _guild_config_cache.
    """
    cached = _guild_config_cache.get(guild_id)
    if cached is not None:
        _guild_config_cache.move_to_end(guild_id)
        return cached

    with SessionLocal() as session:
        config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
        if config is None:
            config = GuildConfig(guild_id=guild_id)
            session.add(config)
            try:
                session.commit()
                session.refresh(config)
            except IntegrityError:
                # Carrera: dos llamadas concurrentes vieron "no existe" al mismo
                # tiempo e insertaron casi a la vez. Ahora que estas funciones
                # corren vía asyncio.to_thread (hilos reales, no serializadas en
                # el hilo del event loop) esto puede pasar de verdad — visto en
                # producción justo después de que on_guild_remove borra la fila
                # de un servidor y varios on_message la vuelven a pedir a la vez.
                # Quien pierde la carrera descarta su intento y relee la fila
                # que sí quedó insertada (mismo patrón que toggle_guild_module).
                session.rollback()
                config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
                if config is None:
                    raise
        session.expunge(config)

    _cache_guild_config(guild_id, config)
    return config


def update_guild_config(guild_id: int, **kwargs) -> GuildConfig:
    """
    Actualiza uno o más campos de la config de un guild.
    Reemplaza la entrada de ese guild en el caché de get_or_create_guild_config
    (no afecta la de otros servidores).
    """
    with SessionLocal() as session:
        config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
        is_new = config is None
        if is_new:
            config = GuildConfig(guild_id=guild_id)
            session.add(config)

        for key, value in kwargs.items():
            if hasattr(config, key):
                setattr(config, key, value)

        if is_new:
            try:
                session.commit()
            except IntegrityError:
                # Misma carrera que get_or_create_guild_config: otra llamada ya
                # insertó la fila entre nuestro SELECT y este INSERT. Descartamos
                # nuestra fila nueva y reaplicamos los mismos cambios sobre la
                # fila que sí quedó insertada.
                session.rollback()
                config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
                if config is None:
                    raise
                for key, value in kwargs.items():
                    if hasattr(config, key):
                        setattr(config, key, value)
                session.commit()
        else:
            session.commit()

        session.refresh(config)
        session.expunge(config)

    # Reemplazar (no solo invalidar) la entrada de ESTE guild — deja el caché
    # con el dato fresco al instante en vez de forzar una relectura de DB en
    # el próximo get_or_create_guild_config, y no toca la entrada de ningún
    # otro servidor.
    _cache_guild_config(guild_id, config)

    return config


def add_warning(guild_id: int, user_id: int, moderator_id: int, reason: str) -> Warning:
    """Registra una nueva advertencia para un usuario."""
    with SessionLocal() as session:
        warning = Warning(
            guild_id=guild_id,
            user_id=user_id,
            moderator_id=moderator_id,
            reason=reason
        )
        session.add(warning)
        session.commit()
        session.refresh(warning)
        return warning


def get_user_warnings(guild_id: int, user_id: int) -> list[Warning]:
    """Devuelve todas las advertencias de un usuario en un servidor específico."""
    with SessionLocal() as session:
        return session.query(Warning).filter_by(guild_id=guild_id, user_id=user_id).all()


# ----------------------------------------------------------------
#  FUNCIONES PARA ZKILLBOARD
# ----------------------------------------------------------------

def add_to_watchlist(guild_id: int, entity_id: int, entity_type: str, entity_name: str = None) -> ZkillWatchlist:
    """Añade una entidad a la lista de seguimiento."""
    with SessionLocal() as session:
        # Evitar duplicados en el mismo guild
        exists = session.query(ZkillWatchlist).filter_by(
            guild_id=guild_id, entity_id=entity_id, entity_type=entity_type
        ).first()
        if exists:
            return exists
        
        item = ZkillWatchlist(
            guild_id=guild_id,
            entity_id=entity_id,
            entity_type=entity_type,
            entity_name=entity_name
        )
        session.add(item)
        session.commit()
        session.refresh(item)
        return item


def remove_from_watchlist(guild_id: int, entity_id: int) -> bool:
    """Elimina una entidad de la lista de seguimiento."""
    with SessionLocal() as session:
        item = session.query(ZkillWatchlist).filter_by(guild_id=guild_id, entity_id=entity_id).first()
        if item:
            session.delete(item)
            session.commit()
            return True
        return False


def get_watchlist(guild_id: int = None) -> list[ZkillWatchlist]:
    """Devuelve la lista de seguimiento. Si guild_id es None, devuelve toda la tabla."""
    with SessionLocal() as session:
        if guild_id:
            return session.query(ZkillWatchlist).filter_by(guild_id=guild_id).all()
        return session.query(ZkillWatchlist).all()


def add_to_automod_list(guild_id: int, list_type: str, item: str) -> AutoModList:
    """Añade un elemento a la lista de automoderación."""
    with SessionLocal() as session:
        # Normalizar item a minúsculas
        item = item.lower().strip()
        # Evitar duplicados
        exists = session.query(AutoModList).filter_by(
            guild_id=guild_id, list_type=list_type, item=item
        ).first()
        if exists:
            return exists
        
        entry = AutoModList(guild_id=guild_id, list_type=list_type, item=item)
        session.add(entry)
        session.commit()
        session.refresh(entry)
        return entry


def remove_from_automod_list(guild_id: int, list_type: str, item: str) -> bool:
    """Elimina un elemento de la lista de automoderación."""
    with SessionLocal() as session:
        item = item.lower().strip()
        entry = session.query(AutoModList).filter_by(
            guild_id=guild_id, list_type=list_type, item=item
        ).first()
        if entry:
            session.delete(entry)
            session.commit()
            return True
        return False


def get_automod_list(guild_id: int, list_type: str) -> list[str]:
    """Devuelve los elementos de una lista específica para un guild."""
    with SessionLocal() as session:
        items = session.query(AutoModList).filter_by(guild_id=guild_id, list_type=list_type).all()
        return [i.item for i in items]


def is_module_enabled(guild_id: int, module_name: str) -> bool:
    """
    Verifica si un módulo está activado para un servidor específico.
    Si no hay registro en la DB, se asume activado por defecto (1).
    """
    with SessionLocal() as session:
        # Normalizar nombre del módulo a minúsculas para evitar discrepancias
        module_name = module_name.lower().strip()
        entry = session.query(GuildModule).filter_by(guild_id=guild_id, module_name=module_name).first()
        if entry is None:
            return True
        return entry.enabled == 1


def toggle_guild_module(guild_id: int, module_name: str, enabled: bool) -> None:
    """Activa o desactiva un módulo para un servidor específico."""
    with SessionLocal() as session:
        module_name = module_name.lower().strip()
        entry = session.query(GuildModule).filter_by(guild_id=guild_id, module_name=module_name).first()
        if entry is None:
            entry = GuildModule(guild_id=guild_id, module_name=module_name, enabled=1 if enabled else 0)
            session.add(entry)
            try:
                session.commit()
            except IntegrityError:
                # Carrera: otro proceso insertó la misma fila entre el SELECT y el INSERT.
                session.rollback()
                entry = session.query(GuildModule).filter_by(
                    guild_id=guild_id, module_name=module_name
                ).first()
                if entry is None:
                    raise
                entry.enabled = 1 if enabled else 0
                session.commit()
        else:
            entry.enabled = 1 if enabled else 0
            session.commit()


# ----------------------------------------------------------------
#  FUNCIONES PARA MÓDULO SOCIAL (Twitch / YouTube / Kick)
# ----------------------------------------------------------------

def count_social_subscriptions(guild_id: int, platform: str) -> int:
    """Cuenta suscripciones de una plataforma en un guild."""
    with SessionLocal() as session:
        return (
            session.query(SocialSubscription)
            .filter_by(guild_id=guild_id, platform=platform.lower().strip())
            .count()
        )


def add_social_subscription(
    guild_id: int,
    platform: str,
    external_id: str,
    display_name: str | None = None,
    login_or_slug: str | None = None,
    custom_message: str | None = None,
) -> tuple[SocialSubscription | None, str]:
    """
    Añade una suscripción social.
    Retorna (item, status) donde status es: 'ok' | 'exists' | 'limit'.
    """
    platform = platform.lower().strip()
    external_id = str(external_id).strip()
    if custom_message is not None:
        custom_message = custom_message.strip() or None
        if custom_message and len(custom_message) > 500:
            custom_message = custom_message[:500]
    with SessionLocal() as session:
        exists = session.query(SocialSubscription).filter_by(
            guild_id=guild_id, platform=platform, external_id=external_id
        ).first()
        if exists:
            return exists, "exists"

        count = (
            session.query(SocialSubscription)
            .filter_by(guild_id=guild_id, platform=platform)
            .count()
        )
        if count >= SOCIAL_MAX_PER_PLATFORM:
            return None, "limit"

        item = SocialSubscription(
            guild_id=guild_id,
            platform=platform,
            external_id=external_id,
            display_name=display_name,
            login_or_slug=login_or_slug,
            custom_message=custom_message,
        )
        session.add(item)
        try:
            session.commit()
            session.refresh(item)
        except IntegrityError:
            # Carrera: otra llamada concurrente insertó la misma suscripción
            # (mismo guild+platform+external_id, choca con uq_social_sub) entre
            # nuestro SELECT de "exists" y este INSERT. Quien pierde la carrera
            # relee la fila ganadora y la trata como si ya existiera — mismo
            # resultado que el usuario habría visto si el orden hubiera sido
            # al revés.
            session.rollback()
            existing = session.query(SocialSubscription).filter_by(
                guild_id=guild_id, platform=platform, external_id=external_id
            ).first()
            if existing is None:
                raise
            return existing, "exists"
        return item, "ok"


def _escape_like(value: str) -> str:
    """Escapa % y _ (comodines de LIKE/ILIKE) para que un valor con esos
    caracteres se busque literal en vez de como patrón — sin esto, ej. buscar
    "test_2" también matchea "testX2" por accidente."""
    return value.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")


def remove_social_subscription(guild_id: int, platform: str, external_id: str) -> bool:
    """Elimina una suscripción por ID externo. True si se borró."""
    platform = platform.lower().strip()
    external_id = str(external_id).strip()
    escaped_id = _escape_like(external_id)
    with SessionLocal() as session:
        item = session.query(SocialSubscription).filter_by(
            guild_id=guild_id, platform=platform, external_id=external_id
        ).first()
        if not item:
            # Fallback: buscar por login_or_slug (case-insensitive)
            item = (
                session.query(SocialSubscription)
                .filter_by(guild_id=guild_id, platform=platform)
                .filter(SocialSubscription.login_or_slug.ilike(escaped_id, escape="\\"))
                .first()
            )
        if not item:
            item = (
                session.query(SocialSubscription)
                .filter_by(guild_id=guild_id, platform=platform)
                .filter(SocialSubscription.display_name.ilike(escaped_id, escape="\\"))
                .first()
            )
        if item:
            session.delete(item)
            session.commit()
            return True
        return False


def get_social_subscriptions(
    guild_id: int | None = None,
    platform: str | None = None,
) -> list[SocialSubscription]:
    """Lista suscripciones. Filtros opcionales por guild y plataforma."""
    with SessionLocal() as session:
        q = session.query(SocialSubscription)
        if guild_id is not None:
            q = q.filter_by(guild_id=guild_id)
        if platform is not None:
            q = q.filter_by(platform=platform.lower().strip())
        return q.all()


def is_social_seen(guild_id: int, platform: str, event_id: str) -> bool:
    """True si el evento ya fue marcado como visto para ese guild."""
    with SessionLocal() as session:
        return (
            session.query(SocialSeen)
            .filter_by(
                guild_id=guild_id,
                platform=platform.lower().strip(),
                event_id=event_id,
            )
            .first()
            is not None
        )


def mark_social_seen(guild_id: int, platform: str, event_id: str) -> None:
    """Marca un evento como visto. Idempotente si ya existe."""
    platform = platform.lower().strip()
    with SessionLocal() as session:
        exists = session.query(SocialSeen).filter_by(
            guild_id=guild_id, platform=platform, event_id=event_id
        ).first()
        if exists:
            return
        session.add(
            SocialSeen(guild_id=guild_id, platform=platform, event_id=event_id)
        )
        session.commit()


# Todas las tablas que guardan datos por-servidor. Si se agrega un modelo
# nuevo con columna guild_id, agregarlo aquí también o delete_guild_data()
# dejará restos de ese servidor en la DB cuando el bot sea expulsado.
_GUILD_SCOPED_MODELS = (
    GuildConfig, GuildModule, Warning, ZkillWatchlist, AutoModList,
    SocialSubscription, SocialSeen, MemberActivity, Prestige,
)


def delete_guild_data(guild_id: int) -> None:
    """
    Borra TODA la configuración y datos guardados de un servidor: config,
    módulos activos, warnings, watchlist de zkill, listas de automod,
    suscripciones y eventos vistos de redes sociales, actividad de miembros
    y prestigio.

    Se llama desde on_guild_remove (main.py) cuando el bot es expulsado o
    sale de un servidor — medida de higiene/seguridad para no dejar
    configuración de servidores donde el bot ya no está (canales, roles,
    warnings) archivada indefinidamente en la DB. Si el servidor reinvita al
    bot más adelante, empieza desde cero (mismo estado que un servidor
    nuevo), no recupera la configuración anterior.
    """
    with SessionLocal() as session:
        for model in _GUILD_SCOPED_MODELS:
            session.query(model).filter(model.guild_id == guild_id).delete(synchronize_session=False)
        session.commit()
    # Solo la entrada de ESTE guild — sin esto, get_or_create_guild_config
    # seguiría devolviendo la config recién borrada desde el caché en vez de
    # recrearla en su próxima llamada.
    _guild_config_cache.pop(guild_id, None)


def init_db() -> None:
    """
    Crea todas las tablas definidas en este archivo si aún no existen.
    Es seguro llamarla cada vez que arranca el bot: no sobreescribe datos existentes.
    Se llama desde main.py antes de cargar los cogs.
    Para agregar una tabla nueva: define la clase aquí y vuelve a correr el bot.
    """
    Base.metadata.create_all(engine)

    # Migraciones manuales para columnas que se agregaron después de la creación inicial
    # SQLAlchemy Base.metadata.create_all() NO agrega columnas a tablas existentes.
    with engine.connect() as conn:
        columns_to_add = [
            ("guild_config", "admin_logs_channel", "BIGINT"),
            ("guild_config", "zkill_min_value", "FLOAT DEFAULT 0.0"),
            ("guild_config", "zkill_show_losses", "INTEGER DEFAULT 1"),
            ("guild_config", "zkill_show_kills", "INTEGER DEFAULT 1"),
            ("guild_config", "role_auto_assign", "BIGINT"),
            ("guild_config", "prestige_enabled", "INTEGER DEFAULT 0"),
            ("guild_config", "welcome_message", "TEXT"),
            ("guild_config", "welcome_enabled", "INTEGER DEFAULT 0"),
            ("guild_config", "created_at", "DATETIME"),
            ("guild_config", "updated_at", "DATETIME"),
            ("guild_config", "automod_enabled", "INTEGER DEFAULT 0"),
            ("guild_config", "automod_threshold_warn", "INTEGER DEFAULT 21"),
            ("guild_config", "automod_threshold_delete", "INTEGER DEFAULT 41"),
            ("guild_config", "automod_threshold_timeout", "INTEGER DEFAULT 61"),
            ("guild_config", "automod_timeout_duration", "INTEGER DEFAULT 10"),
            ("guild_config", "automod_score_new_account", "INTEGER DEFAULT 30"),
            ("guild_config", "automod_score_shortener", "INTEGER DEFAULT 40"),
            ("guild_config", "automod_score_unknown_domain", "INTEGER DEFAULT 15"),
            ("guild_config", "automod_score_blacklist_domain", "INTEGER DEFAULT 50"),
            ("guild_config", "automod_score_scam_words", "INTEGER DEFAULT 25"),
            ("guild_config", "automod_score_mass_ping", "INTEGER DEFAULT 20"),
            ("guild_config", "automod_score_multiple_urls", "INTEGER DEFAULT 15"),
            ("guild_config", "automod_score_spam_pattern", "INTEGER DEFAULT 10"),
            ("guild_config", "automod_score_duplicate", "INTEGER DEFAULT 45"),
            ("guild_config", "automod_score_burst", "INTEGER DEFAULT 25"),
            ("guild_config", "automod_score_channel_spray", "INTEGER DEFAULT 70"),
            ("guild_config", "social_channel", "BIGINT"),
            ("guild_config", "social_role", "BIGINT"),
            ("social_subscriptions", "custom_message", "TEXT"),
        ]

        for table, column, col_type in columns_to_add:
            try:
                # SQLite no soporta IF NOT EXISTS en ALTER TABLE ADD COLUMN de forma directa
                # así que intentamos ejecutarlo y capturamos el error si la columna ya existe.
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}"))
                conn.commit()
                logger.info("Columna '%s' agregada a la tabla '%s'.", column, table)
            except Exception as e:
                # "duplicate column name" es el caso esperado (la columna ya existe
                # de un arranque anterior) y se ignora en silencio. Cualquier otro
                # motivo (DB bloqueada, permisos, disco lleno) se loguea — antes
                # desaparecía sin rastro y la tabla podía quedar inconsistente sin
                # que nadie se enterara.
                if "duplicate column" not in str(e).lower():
                    logger.warning(
                        "Migración de columna '%s.%s' falló por un motivo inesperado: %s",
                        table, column, e,
                    )

        # Índice único en guild_modules (guild_id + module_name).
        # create_all no añade constraints a tablas ya existentes; deduplicamos antes.
        try:
            conn.execute(text(
                """
                DELETE FROM guild_modules
                WHERE id NOT IN (
                    SELECT MAX(id) FROM guild_modules
                    GROUP BY guild_id, module_name
                )
                """
            ))
            conn.commit()
        except Exception:
            logger.exception("Falló la deduplicación de guild_modules antes de crear el índice único.")

        try:
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_guild_module "
                "ON guild_modules (guild_id, module_name)"
            ))
            conn.commit()
        except Exception:
            logger.exception("Falló la creación del índice único uq_guild_module.")

import asyncio
import logging

import discord
from datetime import datetime, timedelta
from database import Prestige, SessionLocal
from services.logging_service import LoggingService

logger = logging.getLogger(__name__)


class PrestigeService:
    BAN_THRESHOLD = -10.0

    @staticmethod
    async def _resolve_member(guild: discord.Guild, user_id: int) -> discord.Member | None:
        """
        Resuelve un Member por ID con fallback a fetch_member si no está en
        caché. Antes add_prestige repetía este mismo patrón dos veces (una
        para el log de cambio de puntos, otra para el baneo automático) con
        un `except:` desnudo que ocultaba cualquier tipo de error, no solo
        "miembro no encontrado".
        """
        member = guild.get_member(user_id)
        if member is not None:
            return member
        try:
            return await guild.fetch_member(user_id)
        except discord.HTTPException:
            return None

    @staticmethod
    def get_prestige_record(session, guild_id: int, user_id: int) -> Prestige:
        """
        Obtiene el registro de prestigio de un usuario. Si no existe, lo crea con 0 puntos.
        """
        record = (
            session.query(Prestige)
            .filter_by(guild_id=guild_id, user_id=user_id)
            .first()
        )
        if record is None:
            record = Prestige(guild_id=guild_id, user_id=user_id, points=0.0)
            session.add(record)
            session.commit()
            session.refresh(record)
        return record

    @staticmethod
    def _apply_prestige_change(guild_id: int, user_id: int, amount: float, reason: str) -> float:
        """Escritura síncrona de puntos — corre en un hilo aparte vía asyncio.to_thread
        para no bloquear el event loop (SQLite/SQLAlchemy son síncronos)."""
        with SessionLocal() as session:
            record = PrestigeService.get_prestige_record(session, guild_id, user_id)
            record.points = round(record.points + amount, 2)
            record.reason = reason
            session.commit()
            return record.points

    @staticmethod
    async def add_prestige(guild_id: int, user_id: int, amount: float, reason: str, bot: discord.Client) -> float:
        """
        Añade (o quita) puntos de prestigio a un usuario.
        Si los puntos llegan al umbral de ban, banea al usuario.
        """
        points = await asyncio.to_thread(
            PrestigeService._apply_prestige_change, guild_id, user_id, amount, reason
        )

        guild = bot.get_guild(guild_id)
        member = await PrestigeService._resolve_member(guild, user_id) if guild else None

        # Log de cambio de prestigio
        if guild:
            await LoggingService.log_action(
                bot, guild,
                "Prestigio · Puntos actualizados",
                "Se registró un cambio en el puntaje de prestigio.",
                discord.Color.orange() if amount < 0 else discord.Color.green(),
                subject=member,
                fields={
                    "Cambio": f"{amount:+.2f}",
                    "Total": f"{points:.2f}",
                    "Motivo": reason,
                },
            )

        if points <= PrestigeService.BAN_THRESHOLD and guild and member:
            try:
                await guild.ban(member, reason=f"Prestigio {points}: {reason}")
                await LoggingService.log_action(
                    bot, guild,
                    "Prestigio · Baneo automático",
                    f"El miembro alcanzó **{points:.2f}** puntos (umbral crítico).",
                    discord.Color.dark_red(),
                    subject=member,
                    fields={"Motivo": reason},
                )
            except discord.Forbidden:
                # Antes: except discord.Forbidden: pass — el fallo desaparecía
                # sin rastro. Ahora se loguea Y se reporta por LoggingService
                # (enviar un embed es un permiso distinto a banear, así que
                # normalmente sí se puede avisar aunque el ban haya fallado).
                logger.warning(
                    "No se pudo banear automáticamente a %s en el guild %s: sin permisos.",
                    user_id, guild_id,
                )
                await LoggingService.log_action(
                    bot, guild,
                    "Prestigio · Baneo automático FALLÓ",
                    f"El miembro alcanzó **{points:.2f}** puntos (umbral crítico) pero el bot "
                    "no tiene permiso para banearlo. Revisa mi rol y permisos.",
                    discord.Color.dark_red(),
                    subject=member,
                    fields={"Motivo": reason},
                )

        return points

    @staticmethod
    def _apply_prestige_reset(guild_id: int, user_id: int, reason: str) -> float:
        """Igual que _apply_prestige_change: I/O síncrono aislado para correr en hilo aparte."""
        with SessionLocal() as session:
            record = PrestigeService.get_prestige_record(session, guild_id, user_id)
            old_points = record.points
            record.points = 0.0
            record.reason = reason
            session.commit()
            return old_points

    @staticmethod
    async def reset_prestige(guild_id: int, user_id: int, bot: discord.Client, admin_user: discord.Member) -> float:
        """
        Resetea el prestigio de un usuario a 0.0.
        """
        old_points = await asyncio.to_thread(
            PrestigeService._apply_prestige_reset, guild_id, user_id, f"Reseteado por {admin_user.name}"
        )

        # Log
        guild = bot.get_guild(guild_id)
        if guild:
            member = await PrestigeService._resolve_member(guild, user_id)

            await LoggingService.log_action(
                bot, guild,
                "Prestigio · Puntos reiniciados",
                "Un administrador restableció el puntaje a **0.00**.",
                discord.Color.blue(),
                actor=admin_user,
                subject=member,
                fields={"Puntaje anterior": f"{old_points:.2f}"},
            )
        return 0.0

    @staticmethod
    def get_points(guild_id: int, user_id: int) -> float:
        """Lectura simple de puntos. Síncrona a propósito: el caller la ejecuta vía
        asyncio.to_thread (mismo patrón que reward_message/get_top_prestige)."""
        with SessionLocal() as session:
            record = PrestigeService.get_prestige_record(session, guild_id, user_id)
            return record.points

    @staticmethod
    def reward_message(guild_id: int, user_id: int, interval_minutes: int = 1, amount: float = 0.1) -> bool:
        """
        Otorga puntos por mensaje si ha pasado el intervalo.
        Retorna True si se otorgaron puntos, False en caso contrario.
        """
        with SessionLocal() as session:
            record = PrestigeService.get_prestige_record(session, guild_id, user_id)
            now = datetime.utcnow()
            if record.last_message_at is None or now - record.last_message_at >= timedelta(minutes=interval_minutes):
                record.points = round(record.points + amount, 2)
                record.last_message_at = now
                session.commit()
                return True
        return False

    @staticmethod
    def get_top_prestige(guild_id: int, limit: int = 10) -> list[Prestige]:
        """
        Obtiene el top N de prestigio en un servidor.
        """
        with SessionLocal() as session:
            return (
                session.query(Prestige)
                .filter_by(guild_id=guild_id)
                .order_by(Prestige.points.desc())
                .limit(limit)
                .all()
            )

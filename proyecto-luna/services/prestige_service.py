import discord
from datetime import datetime, timedelta
from database import Prestige, SessionLocal
from services.logging_service import LoggingService

class PrestigeService:
    BAN_THRESHOLD = -10.0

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
    async def add_prestige(guild_id: int, user_id: int, amount: float, reason: str, bot: discord.Client) -> float:
        """
        Añade (o quita) puntos de prestigio a un usuario.
        Si los puntos llegan al umbral de ban, banea al usuario.
        """
        with SessionLocal() as session:
            record = PrestigeService.get_prestige_record(session, guild_id, user_id)
            record.points = round(record.points + amount, 2)
            record.reason = reason
            session.commit()
            
            points = record.points
            
            # Log de cambio de prestigio
            guild = bot.get_guild(guild_id)
            if guild:
                member = guild.get_member(user_id)
                if not member:
                    try: member = await guild.fetch_member(user_id)
                    except: member = None
                
                await LoggingService.log_action(
                    bot, guild,
                    "Prestigio Actualizado",
                    f"Se ha modificado el prestigio de un usuario.",
                    discord.Color.orange() if amount < 0 else discord.Color.green(),
                    member,
                    fields={
                        "Cambio": f"{amount:+.2f}",
                        "Puntos Totales": f"{points:.2f}",
                        "Razón": reason
                    }
                )

            if points <= PrestigeService.BAN_THRESHOLD:
                guild = bot.get_guild(guild_id)
                if guild:
                    member = guild.get_member(user_id)
                    if not member:
                        try:
                            member = await guild.fetch_member(user_id)
                        except discord.NotFound:
                            member = None
                    
                    if member:
                        try:
                            await guild.ban(member, reason=f"Prestigio {points}: {reason}")
                            await LoggingService.log_action(
                                bot, guild,
                                "Baneo Automático: Prestigio Crítico",
                                f"El usuario ha sido baneado automáticamente al alcanzar {points} puntos de prestigio.",
                                discord.Color.dark_red(),
                                member,
                                fields={"Razón Final": reason}
                            )
                        except discord.Forbidden:
                            # Notificar en logs si es posible
                            pass
            
            return points

    @staticmethod
    async def reset_prestige(guild_id: int, user_id: int, bot: discord.Client, admin_user: discord.Member) -> float:
        """
        Resetea el prestigio de un usuario a 0.0.
        """
        with SessionLocal() as session:
            record = PrestigeService.get_prestige_record(session, guild_id, user_id)
            old_points = record.points
            record.points = 0.0
            record.reason = f"Reseteado por {admin_user.name}"
            session.commit()
            
            # Log
            guild = bot.get_guild(guild_id)
            if guild:
                member = guild.get_member(user_id)
                if not member:
                    try: member = await guild.fetch_member(user_id)
                    except: member = None
                
                await LoggingService.log_action(
                    bot, guild,
                    "Prestigio Reseteado",
                    f"El prestigio del usuario ha sido reiniciado a 0.0 por un administrador.",
                    discord.Color.blue(),
                    member,
                    fields={
                        "Puntos Anteriores": f"{old_points:.2f}",
                        "Administrador": admin_user.mention
                    }
                )
            return 0.0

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

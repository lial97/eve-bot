from typing import Optional
from database import SessionLocal, GuildConfig

class GuildSettingsRepository:
    """Repository for managing guild configurations in the database."""

    @staticmethod
    def get_config(guild_id: int) -> Optional[GuildConfig]:
        """Retrieve the configuration for a specific guild."""
        with SessionLocal() as session:
            # We use first() because guild_id is unique
            return session.query(GuildConfig).filter_by(guild_id=guild_id).first()

    @staticmethod
    def update_role(guild_id: int, role_id: int) -> GuildConfig:
        """
        Update the auto-assign role for a guild.
        Creates the config if it doesn't exist.
        """
        with SessionLocal() as session:
            config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
            if not config:
                config = GuildConfig(guild_id=guild_id)
                session.add(config)
            
            config.role_auto_assign = role_id
            session.commit()
            session.refresh(config)
            return config

    @staticmethod
    def remove_role(guild_id: int) -> Optional[GuildConfig]:
        """
        Remove the auto-assign role for a guild (sets it to None).
        Returns the updated config or None if guild doesn't exist.
        """
        with SessionLocal() as session:
            config = session.query(GuildConfig).filter_by(guild_id=guild_id).first()
            if config:
                config.role_auto_assign = None
                session.commit()
                session.refresh(config)
            return config

import asyncio

import discord
from discord import app_commands

from config import OWNER_IDS
from database import is_module_enabled


async def check_module_enabled(interaction: discord.Interaction, module_name: str) -> bool:
    """
    Verifica si un módulo está activado para el servidor de la interacción.
    Si está desactivado, envía un mensaje efímero al usuario.
    """
    if interaction.guild is None:
        return True  # Comandos en DM siempre permitidos o manejados por otro lado

    enabled = await asyncio.to_thread(is_module_enabled, interaction.guild_id, module_name)
    if not enabled:
        await interaction.response.send_message(
            f"❌ El módulo `{module_name}` está desactivado en este servidor.",
            ephemeral=True,
        )
        return False
    return True


async def is_bot_owner(interaction: discord.Interaction) -> bool:
    """
    Check real para slash commands: solo OWNER_ID / OWNER_IDS del .env.
    No uses solo administrator — cualquier admin de un guild lo pasaría.
    """
    if not OWNER_IDS:
        raise app_commands.CheckFailure(
            "OWNER_ID no está configurado en el .env del bot."
        )
    if interaction.user.id not in OWNER_IDS:
        raise app_commands.CheckFailure(
            "Solo el dueño del bot puede usar este comando."
        )
    return True

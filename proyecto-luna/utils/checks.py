import discord
from database import is_module_enabled

async def check_module_enabled(interaction: discord.Interaction, module_name: str) -> bool:
    """
    Verifica si un módulo está activado para el servidor de la interacción.
    Si está desactivado, envía un mensaje efímero al usuario.
    """
    if interaction.guild is None:
        return True # Comandos en DM siempre permitidos o manejados por otro lado
    
    enabled = is_module_enabled(interaction.guild_id, module_name)
    if not enabled:
        await interaction.response.send_message(
            f"❌ El módulo `{module_name}` está desactivado en este servidor.",
            ephemeral=True
        )
        return False
    return True

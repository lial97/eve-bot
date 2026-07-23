"""
Comandos exclusivos del dueño del bot.

No van en modules.json: se cargan siempre desde main.py.
En Discord solo aparecen en OWNER_GUILD_ID (ver utils/command_sync.py).
"""

from __future__ import annotations

import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from database import get_or_create_guild_config
from utils.checks import is_bot_owner

logger = logging.getLogger(__name__)

# Pausa entre guilds para no disparar rate limits de Discord.
BROADCAST_DELAY_SECONDS = 1.2


class ConfirmBroadcastView(discord.ui.View):
    """Confirmación antes de spamear N servidores."""

    def __init__(self, owner_cog: "Owner", author_id: int, message: str):
        super().__init__(timeout=60)
        self.owner_cog = owner_cog
        self.author_id = author_id
        self.message = message
        self.finished = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Solo quien lanzó el comando puede confirmar.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Enviar a todos", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.finished:
            return
        self.finished = True
        self.stop()
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        await self.owner_cog.run_broadcast(interaction, self.message)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.finished = True
        self.stop()
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            content="Broadcast cancelado.",
            embed=None,
            view=self,
        )


class BroadcastMessageModal(discord.ui.Modal, title="Redactar broadcast"):
    """Modal con TextInput 'paragraph' — a diferencia del parámetro de slash
    command anterior (una sola línea en el cliente de Discord), este campo sí
    admite saltos de línea con Enter."""

    def __init__(self, cog: "Owner"):
        super().__init__()
        self.cog = cog
        self.mensaje = discord.ui.TextInput(
            label="Mensaje del anuncio",
            style=discord.TextStyle.paragraph,
            placeholder="Se enviará al canal de anuncios de cada servidor. Puedes escribir varias líneas.",
            max_length=2000,
            required=True,
        )
        self.add_item(self.mensaje)

    async def on_submit(self, interaction: discord.Interaction):
        mensaje = str(self.mensaje.value).strip()
        if not mensaje:
            await interaction.response.send_message("El mensaje no puede estar vacío.", ephemeral=True)
            return
        await self.cog.show_broadcast_confirmation(interaction, mensaje)


class Owner(commands.Cog):
    """Herramientas privadas del dueño (no es un módulo público)."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="broadcast",
        description="[Dueño] Anuncio a todos los servidores (canal de anuncios)",
    )
    @app_commands.check(is_bot_owner)
    async def broadcast(self, interaction: discord.Interaction):
        """
        Solo visible en OWNER_GUILD_ID. Abre un formulario para redactar el
        mensaje (admite varias líneas) y luego lo envía al announcements_channel
        de cada guild donde esté configurado (/config channel → announcements).
        """
        await interaction.response.send_modal(BroadcastMessageModal(self))

    async def show_broadcast_confirmation(self, interaction: discord.Interaction, mensaje: str) -> None:
        guild_count = len(self.bot.guilds)
        embed = discord.Embed(
            title="Confirmar broadcast",
            description=(
                f"Se intentará enviar este mensaje a **{guild_count}** servidor(es), "
                f"usando el canal **announcements** de cada uno.\n\n"
                f"Los servidores sin canal de anuncios configurado se omitirán."
            ),
            color=discord.Color.orange(),
        )
        preview = mensaje if len(mensaje) <= 1000 else mensaje[:997] + "..."
        embed.add_field(name="Mensaje", value=preview, inline=False)

        view = ConfirmBroadcastView(self, interaction.user.id, mensaje)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    async def run_broadcast(self, interaction: discord.Interaction, mensaje: str) -> None:
        """Recorre todos los guilds y publica en announcements_channel."""
        await interaction.followup.send(
            f"Enviando broadcast a {len(self.bot.guilds)} servidor(es)…",
            ephemeral=True,
        )

        ok: list[str] = []
        failed: list[str] = []

        for guild in list(self.bot.guilds):
            try:
                config = await asyncio.to_thread(get_or_create_guild_config, guild.id)
                channel_id = config.announcements_channel
                if not channel_id:
                    failed.append(f"{guild.name}: sin canal de anuncios")
                    await asyncio.sleep(BROADCAST_DELAY_SECONDS)
                    continue

                channel = guild.get_channel(channel_id)
                if channel is None:
                    try:
                        channel = await self.bot.fetch_channel(channel_id)
                    except discord.HTTPException:
                        channel = None

                if not isinstance(channel, discord.TextChannel):
                    failed.append(f"{guild.name}: canal inválido o inaccesible")
                    await asyncio.sleep(BROADCAST_DELAY_SECONDS)
                    continue

                me = guild.me or guild.get_member(self.bot.user.id)
                if me is not None and not channel.permissions_for(me).send_messages:
                    failed.append(f"{guild.name}: sin permiso de enviar en #{channel.name}")
                    await asyncio.sleep(BROADCAST_DELAY_SECONDS)
                    continue

                await channel.send(mensaje)
                ok.append(f"{guild.name} → #{channel.name}")
                logger.info("Broadcast OK en %s (%s)", guild.name, guild.id)
            except Exception as error:
                failed.append(f"{guild.name}: {error}")
                logger.exception("Broadcast falló en %s (%s)", guild.name, guild.id)

            await asyncio.sleep(BROADCAST_DELAY_SECONDS)

        lines = [
            f"**Broadcast terminado**",
            f"OK: **{len(ok)}** · Fallos/omitidos: **{len(failed)}**",
        ]
        if ok:
            lines.append("\n**Enviados:**\n" + "\n".join(f"• {item}" for item in ok[:25]))
            if len(ok) > 25:
                lines.append(f"… y {len(ok) - 25} más")
        if failed:
            lines.append("\n**Fallos/omitidos:**\n" + "\n".join(f"• {item}" for item in failed[:25]))
            if len(failed) > 25:
                lines.append(f"… y {len(failed) - 25} más")

        summary = "\n".join(lines)
        if len(summary) > 1900:
            summary = summary[:1900] + "\n…"

        await interaction.followup.send(summary, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Owner(bot))

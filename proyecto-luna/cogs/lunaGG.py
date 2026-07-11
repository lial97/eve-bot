import logging
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from database import toggle_guild_module
from utils.checks import check_module_enabled

from utils.riot_api import get_lol_profile, get_tft_profile, RiotAPIError, REGION_CHOICES
from utils.pubg_api import get_pubg_profile, PUBGAPIError, SHARD_CHOICES

logger = logging.getLogger(__name__)

class LunaGG(commands.Cog):
    """
    Módulo LunaGG para consultar estadísticas de League of Legends, TFT y PUBG.
    """

    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # Los comandos del grupo lunagg_admin (enable/disable) deben permitirse siempre 
        # para que el admin pueda activar el módulo si está desactivado.
        if interaction.command.root_parent and interaction.command.root_parent.name == "lunagg":
            return True
        return await check_module_enabled(interaction, "lunagg")

    # --- Comandos Públicos ---

    @app_commands.command(name="lol", description="Consulta el perfil de un jugador de League of Legends")
    @app_commands.describe(
        usuario="Nombre#TAG (ej: Faker#KR1)",
        region="Región del servidor",
    )
    @app_commands.choices(region=[
        app_commands.Choice(name="NA", value="na"),
        app_commands.Choice(name="LAS (Latinoamérica Sur)", value="las"),
        app_commands.Choice(name="LAN (Latinoamérica Norte)", value="lan"),
        app_commands.Choice(name="BR", value="br"),
        app_commands.Choice(name="EUW", value="euw"),
        app_commands.Choice(name="EUNE", value="eune"),
        app_commands.Choice(name="KR", value="kr"),
    ])
    async def lol_slash(
        self,
        interaction: discord.Interaction,
        usuario: str,
        region: app_commands.Choice[str] = None,
    ):
        await interaction.response.defer(ephemeral=False)
        region_value = region.value if region else "na"
        
        try:
            platform = REGION_CHOICES.get(region_value, "na1")
            profile = await get_lol_profile(usuario, platform)

            embed = discord.Embed(
                title=f"League of Legends — {profile['riot_id']}",
                color=discord.Color.blue(),
            )
            embed.add_field(name="Rango (SoloQ)", value=profile["rank"], inline=False)
            if profile["games_counted"]:
                embed.add_field(name="Winrate (últimas 10)", value=f"{profile['winrate_recent']}%", inline=True)
                embed.add_field(name="KDA (últimas 10)", value=str(profile["kda_recent"]), inline=True)
                embed.add_field(
                    name="K/D/A totales",
                    value=f"{profile['kills']}/{profile['deaths']}/{profile['assists']}",
                    inline=True,
                )
            else:
                embed.add_field(name="Partidas recientes", value="Sin partidas recientes para calcular KDA/winrate.", inline=False)

            await interaction.followup.send(embed=embed)
        except RiotAPIError as e:
            await interaction.followup.send(f"❌ {e}")
        except Exception:
            logger.exception("Error en /lol (usuario=%s)", usuario)
            await interaction.followup.send("❌ Error inesperado consultando el perfil de LoL.")

    @app_commands.command(name="tft", description="Consulta el perfil de un jugador de Teamfight Tactics")
    @app_commands.describe(
        usuario="Nombre#TAG (ej: Mortdog#NA1)",
        region="Región del servidor",
    )
    @app_commands.choices(region=[
        app_commands.Choice(name="NA", value="na"),
        app_commands.Choice(name="LAS (Latinoamérica Sur)", value="las"),
        app_commands.Choice(name="LAN (Latinoamérica Norte)", value="lan"),
        app_commands.Choice(name="BR", value="br"),
        app_commands.Choice(name="EUW", value="euw"),
        app_commands.Choice(name="EUNE", value="eune"),
        app_commands.Choice(name="KR", value="kr"),
    ])
    async def tft_slash(
        self,
        interaction: discord.Interaction,
        usuario: str,
        region: app_commands.Choice[str] = None,
    ):
        await interaction.response.defer(ephemeral=False)
        region_value = region.value if region else "na"

        try:
            platform = REGION_CHOICES.get(region_value, "na1")
            profile = await get_tft_profile(usuario, platform)

            embed = discord.Embed(
                title=f"Teamfight Tactics — {profile['riot_id']}",
                color=discord.Color.purple(),
            )
            embed.add_field(name="Rango", value=profile["rank"], inline=False)
            if profile["games_counted"]:
                embed.add_field(name="Top 4 (últimas 10)", value=f"{profile['top4_rate']}%", inline=True)
                embed.add_field(name="Posición promedio", value=str(profile['avg_placement']), inline=True)
            else:
                embed.add_field(name="Partidas recientes", value="Sin partidas recientes.", inline=False)

            await interaction.followup.send(embed=embed)
        except RiotAPIError as e:
            await interaction.followup.send(f"❌ {e}")
        except Exception:
            logger.exception("Error en /tft (usuario=%s)", usuario)
            await interaction.followup.send("❌ Error inesperado consultando el perfil de TFT.")

    @app_commands.command(name="pubg", description="Consulta el perfil de un jugador de PUBG")
    @app_commands.describe(
        usuario="Nombre exacto del jugador",
        region="Plataforma/Shard",
    )
    @app_commands.choices(region=[
        app_commands.Choice(name="Steam (PC)", value="steam"),
        app_commands.Choice(name="Xbox", value="xbox"),
        app_commands.Choice(name="PlayStation", value="psn"),
        app_commands.Choice(name="Kakao", value="kakao"),
    ])
    async def pubg_slash(
        self,
        interaction: discord.Interaction,
        usuario: str,
        region: app_commands.Choice[str] = None,
    ):
        await interaction.response.defer(ephemeral=False)
        region_value = region.value if region else "steam"

        try:
            shard = SHARD_CHOICES.get(region_value, "steam")
            profile = await get_pubg_profile(usuario, shard)

            embed = discord.Embed(
                title=f"PUBG — {profile['player_name']}",
                color=discord.Color.orange(),
            )
            if profile["mode"] is None:
                embed.add_field(name="Estado", value=profile["rank"], inline=False)
            else:
                embed.add_field(name=f"Rango ({profile['mode']})", value=profile["rank"], inline=False)
                embed.add_field(name="Winrate", value=f"{profile['winrate']}%", inline=True)
                embed.add_field(name="KDA", value=str(profile["kda"]), inline=True)
                embed.add_field(name="Victorias", value=f"{profile['wins']}/{profile['rounds_played']}", inline=True)

            await interaction.followup.send(embed=embed)
        except PUBGAPIError as e:
            await interaction.followup.send(f"❌ {e}")
        except Exception:
            logger.exception("Error en /pubg (usuario=%s)", usuario)
            await interaction.followup.send("❌ Error inesperado consultando el perfil de PUBG.")

    # --- Gestión Administrativa ---

    lunagg_admin = app_commands.Group(name="lunagg", description="Administración del módulo LunaGG", default_permissions=discord.Permissions(administrator=True))

    @lunagg_admin.command(name="enable", description="Activa el módulo LunaGG para este servidor")
    async def enable_lunagg(self, interaction: discord.Interaction):
        toggle_guild_module(interaction.guild.id, "lunagg", True)
        await interaction.response.send_message("✅ Módulo **LunaGG** activado para este servidor.", ephemeral=True)

    @lunagg_admin.command(name="disable", description="Desactiva el módulo LunaGG para este servidor")
    async def disable_lunagg(self, interaction: discord.Interaction):
        toggle_guild_module(interaction.guild.id, "lunagg", False)
        await interaction.response.send_message("✅ Módulo **LunaGG** desactivado para este servidor.", ephemeral=True)

async def setup(bot):
    await bot.add_cog(LunaGG(bot))

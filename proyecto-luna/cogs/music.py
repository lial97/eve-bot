import asyncio
from functools import partial

import discord
from discord import app_commands
from discord.ext import commands
from yt_dlp import YoutubeDL

from services.logging_service import LoggingService

# Opciones para yt_dlp: solo audio, sin descargar el archivo (streaming directo).
# noplaylist=True evita que un link de playlist de YouTube encole todo el álbum.
YTDL_OPTIONS = {
    "format": "bestaudio/best",
    "quiet": True,
    "no_warnings": True,
    "default_search": "auto",   # Permite buscar por nombre además de por URL
    "noplaylist": True,
}

# Opciones para FFmpeg:
# -reconnect* → reconecta automáticamente si el stream de YouTube se corta.
# -vn → ignora el video (solo procesa audio), reduce CPU.
FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}


class Music(commands.Cog):
    """
    Cog de música — reproduce audio de YouTube en canales de voz usando yt_dlp + FFmpeg.
    Cola de reproducción en memoria (self.queues), una por servidor.
    Requiere: pip install yt-dlp discord.py[voice] y FFmpeg instalado en el sistema.
    Comandos: !join, !leave, !play, !skip, !stop, !queue
    """

    def __init__(self, bot):
        self.bot = bot
        # Colas en memoria: {guild_id: [{"title": ..., "url": ..., "webpage_url": ...}]}
        # Se borran al reiniciar el bot o al usar !leave / !stop.
        self.queues = {}
        self.ytdl = YoutubeDL(YTDL_OPTIONS)

    def _get_queue(self, guild_id: int) -> list:
        # setdefault crea la lista si el servidor no tiene cola todavía,
        # evitando un KeyError en la primera llamada.
        return self.queues.setdefault(guild_id, [])

    async def _extract_info(self, search: str) -> dict | None:
        """
        Obtiene la info del audio (URL de stream, título) sin descargar el archivo.
        yt_dlp.extract_info es bloqueante (I/O síncrono), por eso se ejecuta en
        run_in_executor para no bloquear el event loop de asyncio mientras busca.
        Si el resultado tiene 'entries', es una playlist — tomamos solo el primer item.
        """
        loop = self.bot.loop
        partial_func = partial(self.ytdl.extract_info, search, download=False)
        data = await loop.run_in_executor(None, partial_func)
        if data is None:
            return None
        if "entries" in data:
            return data["entries"][0]
        return data

    async def _start_playback(self, interaction: discord.Interaction):
        """
        Inicia la reproducción del primer item de la cola.
        Se llama solo cuando el bot NO está reproduciendo nada (/play inicial).
        El callback after_play usa create_task porque after es una función síncrona
        que se llama desde un hilo de FFmpeg — no puede hacer await directamente.
        """
        if interaction.guild is None:
            return

        queue = self._get_queue(interaction.guild.id)
        if not queue:
            return

        voice_client = interaction.guild.voice_client
        if voice_client is None:
            return

        text_channel = interaction.channel
        song = queue.pop(0)
        source = discord.FFmpegPCMAudio(song["url"], **FFMPEG_OPTIONS)

        def after_play(error):
            if error and text_channel is not None:
                self.bot.loop.create_task(text_channel.send(f"Error al reproducir la canción: {error}"))
            self.bot.loop.create_task(self._play_next(interaction))

        voice_client.play(source, after=after_play)
        if text_channel is not None:
            await text_channel.send(f"Reproduciendo ahora: **{song['title']}**")

        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Música: Iniciando Reproducción",
            f"Reproduciendo: **{song['title']}**",
            discord.Color.purple(),
            interaction.user,
            fields={"URL": song.get("webpage_url", "N/A")}
        )
    async def _play_next(self, interaction: discord.Interaction):
        """
        Avanza al siguiente item en la cola al terminar la canción actual.
        Se llama automáticamente desde el callback after_play de FFmpeg.
        Si la cola está vacía, el bot se queda en el canal sin reproducir nada.
        """
        if interaction.guild is None:
            return

        queue = self._get_queue(interaction.guild.id)
        if not queue:
            return
        voice_client = interaction.guild.voice_client
        if voice_client is None:
            return

        text_channel = interaction.channel
        song = queue.pop(0)
        source = discord.FFmpegPCMAudio(song["url"], **FFMPEG_OPTIONS)

        def after_play(error):
            if error and text_channel is not None:
                self.bot.loop.create_task(text_channel.send(f"Error al reproducir la canción: {error}"))
            self.bot.loop.create_task(self._play_next(interaction))

        voice_client.play(source, after=after_play)
        if text_channel is not None:
            await text_channel.send(f"Reproduciendo ahora: **{song['title']}**")

        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Música: Siguiente Canción",
            f"Reproduciendo ahora: **{song['title']}**",
            discord.Color.purple(),
            interaction.user,
            fields={"URL": song.get("webpage_url", "N/A")}
        )

    async def _connect_voice(self, interaction: discord.Interaction):
        """
        Conecta el bot al canal de voz del autor del comando.
        Retorna None si el autor no está en un canal.
        """
        author = interaction.user
        if not isinstance(author, discord.Member):
            msg = "Este comando solo funciona en servidores."
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
            return None

        if author.voice is None or author.voice.channel is None:
            msg = "Debes estar conectado a un canal de voz para usar este comando."
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
            return None

        channel = author.voice.channel
        return await channel.connect()

    @app_commands.command(name="join", description="Conecta el bot al canal de voz del usuario")
    async def join(self, interaction: discord.Interaction):
        """Slash command: /join — conecta el bot al canal de voz."""
        if interaction.guild is None:
            await interaction.response.send_message("Este comando solo funciona en servidores.", ephemeral=True)
            return

        if interaction.guild.voice_client is not None:
            await interaction.response.send_message("Ya estoy en un canal de voz.", ephemeral=True)
            return

        voice_client = await self._connect_voice(interaction)
        if voice_client is not None:
            await LoggingService.log_action(
                self.bot, interaction.guild,
                "Música: Bot Conectado",
                f"El bot se ha unido al canal de voz: **{voice_client.channel.name}**",
                discord.Color.green(),
                interaction.user
            )
            await interaction.response.send_message(f"Conectado a {voice_client.channel.name}.")

    @app_commands.command(name="leave", description="Desconecta el bot del canal de voz")
    async def leave(self, interaction: discord.Interaction):
        """Slash command: /leave — desconecta el bot y limpia la cola."""
        if interaction.guild is None or interaction.guild.voice_client is None:
            await interaction.response.send_message("No estoy conectado a ningún canal de voz.", ephemeral=True)
            return

        channel_name = interaction.guild.voice_client.channel.name
        await interaction.guild.voice_client.disconnect()
        self.queues.pop(interaction.guild.id, None)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Música: Bot Desconectado",
            f"El bot ha dejado el canal de voz: **{channel_name}**",
            discord.Color.red(),
            interaction.user
        )
        await interaction.response.send_message("Me he desconectado del canal de voz.")

    @app_commands.command(name="play", description="Reproduce una canción o añade a la cola")
    @app_commands.describe(search="Nombre o URL de la canción")
    async def play(self, interaction: discord.Interaction, *, search: str):
        """
        Slash command: /play [search]
        Busca la canción en YouTube o URL y la encola.
        """
        if interaction.guild is None:
            await interaction.response.send_message("Este comando solo funciona en servidores.", ephemeral=True)
            return

        # Diferimos la respuesta porque la búsqueda en YouTube puede tardar más de 3 segundos
        await interaction.response.defer()

        voice_client = interaction.guild.voice_client
        if voice_client is None:
            voice_client = await self._connect_voice(interaction)
            if voice_client is None:
                return

        info = await self._extract_info(search)
        if info is None:
            await interaction.followup.send("No pude encontrar la canción solicitada.", ephemeral=True)
            return

        if "url" not in info:
            await interaction.followup.send("No se pudo obtener la URL de reproducción.", ephemeral=True)
            return

        song = {
            "title": info.get("title", "Canción sin título"),
            "url": info["url"],
            "webpage_url": info.get("webpage_url"),
        }
        queue = self._get_queue(interaction.guild.id)
        queue.append(song)

        await interaction.followup.send(f"Añadido a la cola: **{song['title']}**")

        if not voice_client.is_playing():
            await self._start_playback(interaction)

    @app_commands.command(name="skip", description="Salta la canción actual")
    async def skip(self, interaction: discord.Interaction):
        """Slash command: /skip — salta la canción actual."""
        if interaction.guild is None or interaction.guild.voice_client is None:
            await interaction.response.send_message("No estoy reproduciendo nada.", ephemeral=True)
            return

        voice_client = interaction.guild.voice_client
        if voice_client.is_playing():
            voice_client.stop()
            await LoggingService.log_action(
                self.bot, interaction.guild,
                "Música: Canción Saltada",
                "Se ha saltado la canción actual.",
                discord.Color.orange(),
                interaction.user
            )
            await interaction.response.send_message("Canción saltada.")
        else:
            await interaction.response.send_message("No hay reproducción activa.", ephemeral=True)

    @app_commands.command(name="stop", description="Detiene la reproducción y borra la cola")
    async def stop(self, interaction: discord.Interaction):
        """Slash command: /stop — detiene la reproducción y borra la cola."""
        if interaction.guild is None or interaction.guild.voice_client is None:
            await interaction.response.send_message("No estoy reproduciendo nada.", ephemeral=True)
            return

        voice_client = interaction.guild.voice_client
        voice_client.stop()
        self.queues.pop(interaction.guild.id, None)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Música: Reproducción Detenida",
            "Se ha detenido la música y limpiado la cola.",
            discord.Color.red(),
            interaction.user
        )
        await interaction.response.send_message("Reproducción detenida y cola borrada.")

    @app_commands.command(name="queue", description="Muestra la cola de reproducción")
    async def queue_command(self, interaction: discord.Interaction):
        """Slash command: /queue — muestra las canciones pendientes en la cola."""
        if interaction.guild is None:
            await interaction.response.send_message("Este comando solo funciona en servidores.", ephemeral=True)
            return

        queue = self._get_queue(interaction.guild.id)
        if not queue:
            await interaction.response.send_message("La cola de reproducción está vacía.", ephemeral=True)
            return

        lines = [f"{index + 1}. {item['title']}" for index, item in enumerate(queue)]
        await interaction.response.send_message("Cola de reproducción:\n" + "\n".join(lines))


async def setup(bot):
    await bot.add_cog(Music(bot))

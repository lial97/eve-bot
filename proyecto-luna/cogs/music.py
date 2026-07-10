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
    Comandos: /join, /leave, /play, /skip, /stop (pausa), /resume, /playlist
    """

    def __init__(self, bot):
        self.bot = bot
        # Colas en memoria: {guild_id: [{"title": ..., "url": ..., "webpage_url": ...}]}
        # Se borran al reiniciar el bot o al usar !leave / !stop.
        self.queues = {}
        # Tareas de desconexión automática: {guild_id: asyncio.Task}
        self.disconnect_tasks = {}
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
        Si la cola está vacía, el bot inicia un temporizador de 5 minutos para desconectarse.
        """
        if interaction.guild is None:
            return

        queue = self._get_queue(interaction.guild.id)
        if not queue:
            # Si la cola está vacía, iniciamos el temporizador de desconexión
            self.bot.loop.create_task(self._schedule_disconnect(interaction))
            return
        
        # Si hay canciones, nos aseguramos de que no haya una tarea de desconexión pendiente
        self._cancel_disconnect_task(interaction.guild.id)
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

    async def _schedule_disconnect(self, interaction: discord.Interaction):
        """Programa la desconexión automática tras 5 minutos de inactividad."""
        guild_id = interaction.guild.id
        
        # Cancelar cualquier tarea previa por si acaso
        self._cancel_disconnect_task(guild_id)
        
        # Crear la nueva tarea
        task = self.bot.loop.create_task(self._disconnect_after_delay(interaction, 300))
        self.disconnect_tasks[guild_id] = task

    def _cancel_disconnect_task(self, guild_id: int):
        """Cancela la tarea de desconexión si existe."""
        task = self.disconnect_tasks.pop(guild_id, None)
        if task:
            task.cancel()

    async def _disconnect_after_delay(self, interaction: discord.Interaction, delay: int):
        """Espera el tiempo indicado y desconecta al bot si no hay nada en reproducción."""
        try:
            await asyncio.sleep(delay)
            voice_client = interaction.guild.voice_client
            if voice_client and not voice_client.is_playing() and not self._get_queue(interaction.guild.id):
                await voice_client.disconnect()
                self.queues.pop(interaction.guild.id, None)
                self.disconnect_tasks.pop(interaction.guild.id, None)
                
                if interaction.channel:
                    await interaction.channel.send("Me he desconectado automáticamente por inactividad (5 minutos sin canciones en cola).")
                
                await LoggingService.log_action(
                    self.bot, interaction.guild,
                    "Música: Auto-Desconexión",
                    "El bot se ha desconectado automáticamente por inactividad.",
                    discord.Color.red(),
                    self.bot.user
                )
        except asyncio.CancelledError:
            pass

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
        return await channel.connect(self_deaf=True)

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
        self._cancel_disconnect_task(interaction.guild.id)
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

        # Si había una tarea de desconexión, la cancelamos porque ya hay música
        self._cancel_disconnect_task(interaction.guild.id)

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
        if voice_client.is_playing() or voice_client.is_paused():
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

    @app_commands.command(name="stop", description="Pausa la reproducción (usa /resume para continuar por donde quedó)")
    async def stop(self, interaction: discord.Interaction):
        """
        Slash command: /stop — pausa la reproducción SIN borrar la cola ni desconectar.
        Antes /stop detenía todo y borraba la cola; ahora es una pausa real: usa /resume
        para retomar exactamente por donde iba (discord.py pausa el stream de FFmpeg
        directamente, no hay que re-buscar ni re-descargar nada).
        Si quieres vaciar la cola y desconectar del todo, usa /leave.
        """
        if interaction.guild is None or interaction.guild.voice_client is None:
            await interaction.response.send_message("No estoy reproduciendo nada.", ephemeral=True)
            return

        voice_client = interaction.guild.voice_client
        if not voice_client.is_playing():
            await interaction.response.send_message("No hay ninguna canción reproduciéndose ahora mismo.", ephemeral=True)
            return

        voice_client.pause()
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Música: Reproducción Pausada",
            "Se ha pausado la música. Usa /resume para continuar.",
            discord.Color.orange(),
            interaction.user
        )
        await interaction.response.send_message("⏸️ Reproducción pausada. Usa `/resume` para continuar por donde quedó.")

    @app_commands.command(name="resume", description="Reanuda la música pausada con /stop")
    async def resume(self, interaction: discord.Interaction):
        """Slash command: /resume — reanuda la reproducción pausada, desde el mismo punto."""
        if interaction.guild is None or interaction.guild.voice_client is None:
            await interaction.response.send_message("No estoy conectado a ningún canal de voz.", ephemeral=True)
            return

        voice_client = interaction.guild.voice_client
        if not voice_client.is_paused():
            await interaction.response.send_message("No hay ninguna reproducción pausada ahora mismo.", ephemeral=True)
            return

        voice_client.resume()
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Música: Reproducción Reanudada",
            "Se ha reanudado la música.",
            discord.Color.green(),
            interaction.user
        )
        await interaction.response.send_message("▶️ Reproducción reanudada.")

    @app_commands.command(name="playlist", description="Muestra la lista de reproducción actual")
    async def playlist_command(self, interaction: discord.Interaction):
        """Slash command: /playlist — muestra las canciones pendientes en la cola (antes /queue)."""
        if interaction.guild is None:
            await interaction.response.send_message("Este comando solo funciona en servidores.", ephemeral=True)
            return

        queue = self._get_queue(interaction.guild.id)
        if not queue:
            await interaction.response.send_message("La lista de reproducción está vacía.", ephemeral=True)
            return

        lines = [f"{index + 1}. {item['title']}" for index, item in enumerate(queue)]
        await interaction.response.send_message("Lista de reproducción:\n" + "\n".join(lines))


async def setup(bot):
    await bot.add_cog(Music(bot))

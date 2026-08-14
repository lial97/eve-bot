import asyncio
import logging
import os
import tempfile
import uuid

import discord
from discord import app_commands
from discord.ext import commands
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from config import YTDL_COOKIEFILE, YTDL_DENO_PATH
from services.logging_service import LoggingService
from utils.checks import check_module_enabled

logger = logging.getLogger(__name__)

# Carpeta temporal donde se descarga el audio antes de reproducirlo.
# Se usa un archivo por canción (nombre único con uuid) para evitar choques
# entre canciones de distintos servidores reproduciéndose al mismo tiempo.
MUSIC_CACHE_DIR = os.path.join(tempfile.gettempdir(), "lunabot_music")
os.makedirs(MUSIC_CACHE_DIR, exist_ok=True)

# Opciones base para yt_dlp.
# noplaylist=True evita que un link de playlist de YouTube encole todo el álbum.
#
# IMPORTANTE — por qué se descarga a archivo en vez de streamear la URL directa:
# Las URLs de audio que YouTube entrega (googlevideo.com) están cada vez más
# atadas a la sesión que resolvió su challenge de JavaScript (yt-dlp + deno).
# Si le pasamos esa URL directo a FFmpeg, YouTube devuelve 403 aunque copiemos
# los headers, porque la petición no viene de la misma "sesión". La solución
# confiable es dejar que yt-dlp descargue el archivo (con sus cookies, headers
# y reintentos) y que FFmpeg reproduzca ese archivo ya en disco.
YTDL_OPTIONS = {
    # Prioriza audio ≤128 kbps: archivos más pequeños y descarga más rápida.
    # Suficiente para voz en Discord; si no hay match, cae a worstaudio/best.
    "format": "bestaudio[abr<=128]/worstaudio/best",
    "quiet": True,
    "no_warnings": True,
    "default_search": "auto",   # Permite buscar por nombre además de por URL
    "noplaylist": True,
    # Cookies de una cuenta de YouTube dedicada — necesarias porque el servidor
    # corre en una IP de datacenter (Oracle Cloud) y YouTube bloquea esas IPs
    # con "Sign in to confirm you're not a bot" si no hay sesión. Ruta viene de
    # YTDL_COOKIEFILE en .env (antes hardcodeada al home de un usuario del
    # sistema — rompía en cualquier otra máquina y filtraba ese usuario en el repo).
    "cookiefile": YTDL_COOKIEFILE,
    # Permite a yt-dlp descargar el script que resuelve el challenge de JS de
    # YouTube (requiere el runtime de JS "deno" instalado en el sistema).
    "remote_components": ["ejs:github"],
    # Ruta al binario de deno — configurable vía YTDL_DENO_PATH (default "deno",
    # confía en el PATH) para no depender de que el PATH del proceso que corre
    # el bot tenga agregado ~/.deno/bin.
    "js_runtimes": {"deno": {"path": YTDL_DENO_PATH}},
    # Forzamos el cliente "web_embedded": desde ago/2026 YouTube exige un PO
    # Token (proof-of-origin) para los formatos de audio de los clientes
    # android_vr/tv/mweb, y sin ese token la descarga real del stream devuelve
    # 403 aunque la extracción de metadata funcione. web_embedded es, por ahora,
    # el único cliente que entrega URLs descargables sin requerir PO Token.
    # Ver https://github.com/yt-dlp/yt-dlp/issues/12482
    "extractor_args": {"youtube": {"player_client": ["web_embedded"]}},
}

# Opciones para FFmpeg al reproducir un archivo YA DESCARGADO en disco.
# -vn → ignora el video (solo procesa audio), reduce CPU.
FFMPEG_OPTIONS = {
    "before_options": "",
    "options": "-vn",
}

# Tope de canciones en cola por servidor — sin esto, un usuario puede encolar
# /play en bucle y llenar MUSIC_CACHE_DIR de descargas sin ningún límite.
MAX_QUEUE_SIZE = 25


class Music(commands.Cog):
    """
    Cog de música — descarga audio de YouTube con yt_dlp y lo reproduce en
    canales de voz con FFmpeg a partir del archivo ya descargado en disco
    (no se streamea la URL directa de YouTube; ver nota en YTDL_OPTIONS).
    Cola de reproducción en memoria (self.queues), una por servidor.
    Requiere: pip install yt-dlp discord.py[voice] y FFmpeg instalado en el sistema.
    Comandos: /join, /leave, /play, /skip, /stop (pausa), /resume, /playlist
    """

    def __init__(self, bot):
        self.bot = bot
        # Colas en memoria: {guild_id: [{"title": ..., "file_path": ..., "webpage_url": ...}]}
        # Se borran al reiniciar el bot o al usar !leave / !stop.
        self.queues = {}
        # Tareas de desconexión automática: {guild_id: asyncio.Task}
        self.disconnect_tasks = {}

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "music")

    def _get_queue(self, guild_id: int) -> list:
        # setdefault crea la lista si el servidor no tiene cola todavía,
        # evitando un KeyError en la primera llamada.
        return self.queues.setdefault(guild_id, [])

    async def _download_audio(self, search: str, *, on_metadata_ready=None) -> dict | None:
        """
        Resuelve y descarga el audio en una sola llamada a yt-dlp (antes eran dos
        llamadas independientes — _extract_metadata + _download_audio — que
        resolvían el video dos veces, pagando dos veces el challenge JS de
        YouTube vía Deno y la autenticación con cookies. Fusionarlas reduce a
        la mitad ese costo fijo por canción).

        `search` puede ser una URL de YouTube o un término de búsqueda.
        `on_metadata_ready(title)`, si se pasa, se invoca en cuanto yt-dlp
        resuelve el título (vía progress_hooks), sin esperar a que termine la
        descarga completa — permite avisarle al usuario qué se encontró
        mientras el archivo sigue bajando. Corre en el hilo del executor, no
        en el loop de asyncio.
        Es bloqueante (I/O + red), por eso se ejecuta en run_in_executor.
        """
        loop = self.bot.loop
        unique_id = uuid.uuid4().hex
        notified = False

        def _on_progress(status):
            nonlocal notified
            if notified or on_metadata_ready is None:
                return
            title = status.get("info_dict", {}).get("title")
            if not title:
                return
            notified = True
            asyncio.run_coroutine_threadsafe(on_metadata_ready(title), loop)

        download_opts = {
            **YTDL_OPTIONS,
            "outtmpl": os.path.join(MUSIC_CACHE_DIR, f"{unique_id}.%(ext)s"),
            "progress_hooks": [_on_progress],
        }

        def _run():
            try:
                with YoutubeDL(download_opts) as ydl:
                    info = ydl.extract_info(search, download=True)
                    if info and "entries" in info:
                        info = info["entries"][0]
                    return info
            except DownloadError as e:
                # Video privado/eliminado/restringido, búsqueda sin resultados,
                # error de descarga, etc. — sin este try/except la excepción se
                # propagaba hasta play(), que ya había hecho defer(): nadie
                # llamaba a followup.send() y la interacción se quedaba
                # "pensando" hasta expirar sola, sin mensaje de error.
                logger.info("yt-dlp no pudo resolver/descargar %r: %s", search, e)
                return None

        info = await loop.run_in_executor(None, _run)
        if info is None:
            return None

        downloads = info.get("requested_downloads") or []
        if not downloads or "filepath" not in downloads[0]:
            return None

        return {
            "title": info.get("title", "Canción sin título"),
            "webpage_url": info.get("webpage_url"),
            "file_path": downloads[0]["filepath"],
        }

    @staticmethod
    def _cleanup_file(file_path: str | None):
        """Borra el archivo de audio temporal tras terminar de reproducirlo."""
        if not file_path:
            return
        try:
            os.remove(file_path)
        except OSError:
            pass

    async def _advance_queue(
        self,
        interaction: discord.Interaction,
        log_title: str,
        actor: discord.abc.User | None = None,
    ) -> None:
        """
        Reproduce el siguiente item de la cola y encadena automáticamente el
        que sigue después vía el callback after_play. Compartido por /play
        (primera canción) y por el propio after_play (siguiente canción tras
        cada corte) — antes eran dos copias casi idénticas (_start_playback y
        _play_next) que ya habían divergido: una pasaba actor= al log de
        LoggingService, la otra no.

        Si la cola está vacía, programa la desconexión automática por
        inactividad en vez de reproducir.
        """
        if interaction.guild is None:
            return

        queue = self._get_queue(interaction.guild.id)
        if not queue:
            self.bot.loop.create_task(self._schedule_disconnect(interaction))
            return

        self._cancel_disconnect_task(interaction.guild.id)
        voice_client = interaction.guild.voice_client
        if voice_client is None:
            return

        text_channel = interaction.channel
        song = queue.pop(0)
        source = discord.FFmpegPCMAudio(song["file_path"], **FFMPEG_OPTIONS)

        def after_play(error):
            # after_play corre en el hilo del reproductor de audio de discord.py
            # (AudioPlayer), NO en el hilo del event loop de asyncio. loop.create_task()
            # solo es seguro llamarlo desde el hilo del loop; desde otro hilo puede
            # correr en carrera con el propio scheduler del loop. run_coroutine_threadsafe
            # es la forma correcta de programar una corrutina desde un hilo externo.
            if error and text_channel is not None:
                asyncio.run_coroutine_threadsafe(
                    text_channel.send(f"Error al reproducir la canción: {error}"), self.bot.loop
                )
            self._cleanup_file(song.get("file_path"))
            asyncio.run_coroutine_threadsafe(
                self._advance_queue(interaction, "Música · Siguiente en cola"), self.bot.loop
            )

        voice_client.play(source, after=after_play)
        if text_channel is not None:
            await text_channel.send(f"Reproduciendo ahora: **{song['title']}**")

        await LoggingService.log_action(
            self.bot, interaction.guild,
            log_title,
            f"**{song['title']}**",
            discord.Color.purple(),
            actor=actor,
            fields={"Enlace": LoggingService.format_link("YouTube", song.get("webpage_url"))},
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
                    "Música · Desconexión automática",
                    "El bot salió del canal de voz tras **5 minutos** sin canciones en cola.",
                    discord.Color.red(),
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
        try:
            return await channel.connect(self_deaf=True)
        except asyncio.TimeoutError:
            # A veces la conexión de voz falla por un bache momentáneo de red.
            # Reintentamos una vez antes de darnos por vencidos.
            try:
                return await channel.connect(self_deaf=True)
            except asyncio.TimeoutError:
                msg = (
                    "No pude conectarme al canal de voz (tardó demasiado en responder). "
                    "Puede ser un problema momentáneo de conexión — intenta el comando de nuevo en un momento."
                )
                if interaction.response.is_done():
                    await interaction.followup.send(msg, ephemeral=True)
                else:
                    await interaction.response.send_message(msg, ephemeral=True)
                return None
        except discord.ClientException:
            # "Already connected to a voice channel" — el bot tiene un
            # VoiceClient colgado para este guild (típicamente una desconexión
            # previa que no limpió bien el estado interno de discord.py, no
            # un problema de red). Forzamos la desconexión de ese VoiceClient
            # viejo y reintentamos una vez.
            stale = interaction.guild.voice_client if interaction.guild else None
            if stale is not None:
                try:
                    await stale.disconnect(force=True)
                except Exception:
                    pass
            try:
                return await channel.connect(self_deaf=True)
            except (asyncio.TimeoutError, discord.ClientException):
                msg = (
                    "No pude conectarme al canal de voz (conflicto con una conexión anterior). "
                    "Intenta el comando de nuevo en un momento."
                )
                if interaction.response.is_done():
                    await interaction.followup.send(msg, ephemeral=True)
                else:
                    await interaction.response.send_message(msg, ephemeral=True)
                return None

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
                "Música · Conexión al canal",
                f"Canal de voz: **{voice_client.channel.name}**",
                discord.Color.green(),
                actor=interaction.user,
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
        # Limpia los archivos de audio pendientes en la cola antes de vaciarla
        for song in self._get_queue(interaction.guild.id):
            self._cleanup_file(song.get("file_path"))
        self.queues.pop(interaction.guild.id, None)
        self._cancel_disconnect_task(interaction.guild.id)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Música · Desconexión",
            f"Canal de voz: **{channel_name}**",
            discord.Color.red(),
            actor=interaction.user,
        )
        await interaction.response.send_message("Me he desconectado del canal de voz.")

    @app_commands.command(name="play", description="Reproduce una canción o añade a la cola")
    @app_commands.describe(search="Nombre o URL de la canción")
    async def play(self, interaction: discord.Interaction, *, search: str):
        """
        Slash command: /play [search]
        Resuelve y descarga el audio en una sola llamada a yt-dlp (_download_audio),
        avisando al usuario en cuanto se conoce el título sin esperar a que
        termine la descarga completa.
        """
        if interaction.guild is None:
            await interaction.response.send_message("Este comando solo funciona en servidores.", ephemeral=True)
            return

        # Diferimos la respuesta porque descargar el audio puede tardar más de 3 segundos
        await interaction.response.defer()

        if len(self._get_queue(interaction.guild.id)) >= MAX_QUEUE_SIZE:
            await interaction.followup.send(
                f"La cola ya tiene el máximo de {MAX_QUEUE_SIZE} canciones. Esperá a que avance antes de agregar más.",
                ephemeral=True,
            )
            return

        voice_client = interaction.guild.voice_client
        if voice_client is None:
            voice_client = await self._connect_voice(interaction)
            if voice_client is None:
                return

        status_msg = await interaction.followup.send("🔎 Buscando…", wait=True)

        async def _on_metadata_ready(title: str):
            await status_msg.edit(content=f"🔍 Encontré: **{title}** — descargando…")

        song = await self._download_audio(search, on_metadata_ready=_on_metadata_ready)
        if song is None:
            await status_msg.edit(
                content="No pude encontrar o descargar la canción solicitada. Intenta de nuevo o usa otra URL."
            )
            return

        queue = self._get_queue(interaction.guild.id)
        queue.append(song)

        # Si había una tarea de desconexión, la cancelamos porque ya hay música
        self._cancel_disconnect_task(interaction.guild.id)

        await status_msg.edit(content=f"✅ Añadido a la cola: **{song['title']}**")

        if not voice_client.is_playing():
            await self._advance_queue(interaction, "Música · Reproducción iniciada", actor=interaction.user)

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
                "Música · Canción saltada",
                "Se omitió la pista en reproducción.",
                discord.Color.orange(),
                actor=interaction.user,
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
            "Música · Reproducción pausada",
            "La cola se mantiene. Usa `/resume` para continuar.",
            discord.Color.orange(),
            actor=interaction.user,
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
            "Música · Reproducción reanudada",
            "La reproducción continúa desde donde se pausó.",
            discord.Color.green(),
            actor=interaction.user,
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

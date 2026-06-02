import asyncio
from functools import partial

import discord
from discord.ext import commands
from yt_dlp import YoutubeDL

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

    async def _start_playback(self, ctx: commands.Context):
        """
        Inicia la reproducción del primer item de la cola.
        Se llama solo cuando el bot NO está reproduciendo nada (!play inicial).
        El callback after_play usa create_task porque after es una función síncrona
        que se llama desde un hilo de FFmpeg — no puede hacer await directamente.
        """
        queue = self._get_queue(ctx.guild.id)
        if not queue or ctx.guild is None:
            return

        voice_client = ctx.guild.voice_client
        if voice_client is None:
            return

        song = queue.pop(0)
        source = discord.FFmpegPCMAudio(song["url"], **FFMPEG_OPTIONS)

        def after_play(error):
            if error:
                self.bot.loop.create_task(ctx.send(f"Error al reproducir la canción: {error}"))
            self.bot.loop.create_task(self._play_next(ctx))

        voice_client.play(source, after=after_play)
        await ctx.send(f"Reproduciendo ahora: **{song['title']}**")

    async def _play_next(self, ctx: commands.Context):
        """
        Avanza al siguiente item en la cola al terminar la canción actual.
        Se llama automáticamente desde el callback after_play de FFmpeg.
        Si la cola está vacía, el bot se queda en el canal sin reproducir nada.
        """
        queue = self._get_queue(ctx.guild.id)
        if not queue:
            return
        voice_client = ctx.guild.voice_client
        if voice_client is None:
            return

        song = queue.pop(0)
        source = discord.FFmpegPCMAudio(song["url"], **FFMPEG_OPTIONS)

        def after_play(error):
            if error:
                self.bot.loop.create_task(ctx.send(f"Error al reproducir la canción: {error}"))
            self.bot.loop.create_task(self._play_next(ctx))

        voice_client.play(source, after=after_play)
        await ctx.send(f"Reproduciendo ahora: **{song['title']}**")

    async def _connect_voice(self, ctx: commands.Context):
        """
        Conecta el bot al canal de voz del autor del comando.
        Retorna None (en lugar de lanzar excepción) si el autor no está en un canal,
        para que los comandos puedan hacer `if voice_client is None: return` limpiamente.
        """
        if ctx.author.voice is None or ctx.author.voice.channel is None:
            await ctx.send("Debes estar conectado a un canal de voz para usar este comando.")
            return None

        channel = ctx.author.voice.channel
        return await channel.connect()

    @commands.command(name="join")
    async def join(self, ctx: commands.Context):
        """Comando: !join — conecta el bot al canal de voz del usuario."""
        if ctx.guild is None:
            return

        if ctx.guild.voice_client is not None:
            await ctx.send("Ya estoy en un canal de voz.")
            return

        voice_client = await self._connect_voice(ctx)
        if voice_client is not None:
            await ctx.send(f"Conectado a {voice_client.channel.name}.")

    @commands.command(name="leave")
    async def leave(self, ctx: commands.Context):
        """Comando: !leave — desconecta el bot y limpia la cola de ese servidor."""
        if ctx.guild is None or ctx.guild.voice_client is None:
            await ctx.send("No estoy conectado a ningún canal de voz.")
            return

        await ctx.guild.voice_client.disconnect()
        # Borramos la cola del servidor al salir para evitar que queden canciones
        # "fantasma" si el bot vuelve a conectarse más tarde.
        self.queues.pop(ctx.guild.id, None)
        await ctx.send("Me he desconectado del canal de voz.")

    @commands.command(name="play")
    async def play(self, ctx: commands.Context, *, search: str):
        """
        Comando: !play [nombre o URL] — añade una canción a la cola y reproduce si está libre.
        Si el bot no está en un canal de voz, se une automáticamente al del usuario.
        Si ya hay algo reproduciéndose, la canción se encola para después.
        """
        if ctx.guild is None:
            return

        voice_client = ctx.guild.voice_client
        if voice_client is None:
            voice_client = await self._connect_voice(ctx)
            if voice_client is None:
                return

        info = await self._extract_info(search)
        if info is None:
            await ctx.send("No pude encontrar la canción solicitada.")
            return

        if "url" not in info:
            await ctx.send("No se pudo obtener la URL de reproducción.")
            return

        song = {
            "title": info.get("title", "Canción sin título"),
            "url": info["url"],
            "webpage_url": info.get("webpage_url"),
        }
        queue = self._get_queue(ctx.guild.id)
        queue.append(song)

        await ctx.send(f"Añadido a la cola: **{song['title']}**")

        # Solo iniciamos la reproducción si el bot está libre;
        # si ya está reproduciendo, after_play llamará a _play_next automáticamente.
        if not voice_client.is_playing():
            await self._start_playback(ctx)

    @commands.command(name="skip")
    async def skip(self, ctx: commands.Context):
        """
        Comando: !skip — detiene la canción actual.
        FFmpeg llama a after_play al terminar, que encadena _play_next con la siguiente.
        """
        if ctx.guild is None or ctx.guild.voice_client is None:
            await ctx.send("No estoy reproduciendo nada.")
            return

        voice_client = ctx.guild.voice_client
        if voice_client.is_playing():
            voice_client.stop()
            await ctx.send("Canción saltada.")
        else:
            await ctx.send("No hay reproducción activa.")

    @commands.command(name="stop")
    async def stop(self, ctx: commands.Context):
        """
        Comando: !stop — detiene la reproducción y vacía la cola, pero no desconecta el bot.
        Para desconectar también, usar !leave.
        """
        if ctx.guild is None or ctx.guild.voice_client is None:
            await ctx.send("No estoy reproduciendo nada.")
            return

        voice_client = ctx.guild.voice_client
        voice_client.stop()
        self.queues.pop(ctx.guild.id, None)
        await ctx.send("Reproducción detenida y cola borrada.")

    @commands.command(name="queue")
    async def queue_command(self, ctx: commands.Context):
        """Comando: !queue — muestra las canciones pendientes en la cola (no incluye la actual)."""
        if ctx.guild is None:
            return

        queue = self._get_queue(ctx.guild.id)
        if not queue:
            await ctx.send("La cola de reproducción está vacía.")
            return

        lines = [f"{index + 1}. {item['title']}" for index, item in enumerate(queue)]
        await ctx.send("Cola de reproducción:\n" + "\n".join(lines))


async def setup(bot):
    await bot.add_cog(Music(bot))

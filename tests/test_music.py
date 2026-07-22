import asyncio
from types import SimpleNamespace

from yt_dlp.utils import DownloadError

import cogs.music as music_module
from cogs.music import Music


class _FakeYDLRaises:
    """Sustituto de yt_dlp.YoutubeDL cuyo extract_info siempre falla,
    simulando un video privado/eliminado/restringido por región."""

    def __init__(self, opts):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, *args, **kwargs):
        raise DownloadError("Video no disponible")


def _make_music_cog():
    fake_bot = SimpleNamespace(loop=asyncio.get_event_loop())
    return Music(bot=fake_bot)


async def test_extract_metadata_returns_none_on_download_error(monkeypatch):
    """
    Bug corregido: antes _extract_metadata no capturaba DownloadError, así que
    la excepción se propagaba hasta play() (que ya había hecho defer()) sin
    que nadie llamara a followup.send() — la interacción se quedaba
    "pensando" hasta expirar sola.
    """
    monkeypatch.setattr(music_module, "YoutubeDL", _FakeYDLRaises)
    cog = _make_music_cog()

    result = await cog._extract_metadata("una canción que no existe")

    assert result is None


async def test_download_audio_returns_none_on_download_error(monkeypatch):
    monkeypatch.setattr(music_module, "YoutubeDL", _FakeYDLRaises)
    cog = _make_music_cog()

    result = await cog._download_audio("https://youtube.com/watch?v=no-existe")

    assert result is None

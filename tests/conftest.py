import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

# Los cogs/services importan entre sí como paquetes de nivel superior
# (from database import ..., from config import ...), igual que main.py.
# pytest se ejecuta desde la raíz del repo, así que hay que agregar
# proyecto-luna/ al sys.path para que esos imports funcionen igual que en
# producción.
PROJECT_ROOT = Path(__file__).parent.parent / "proyecto-luna"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture
def guild_config_stub():
    """
    Stub de GuildConfig con los campos de puntaje que usa AutoModService,
    para no depender de una base de datos real en los tests.
    """
    return SimpleNamespace(
        automod_enabled=1,
        automod_score_new_account=10,
        automod_score_shortener=40,
        automod_score_blacklist_domain=100,
        automod_score_unknown_domain=15,
        automod_score_multiple_urls=10,
        automod_score_scam_words=25,
        automod_score_mass_ping=20,
        automod_score_spam_pattern=10,
        automod_score_duplicate=45,
        automod_score_burst=25,
        automod_score_channel_spray=70,
    )


@pytest.fixture
def make_message():
    """
    Factory de un discord.Message "falso" (SimpleNamespace) con solo los
    atributos que AutoModService.analyze_message realmente lee. Evita tener
    que construir un discord.Message real, que requiere estado interno de
    discord.py (conexión, caché, etc.) no disponible en tests unitarios.
    """
    def _make(*, guild_id: int, user_id: int, channel_id: int, content: str = "hola",
              mentions=None, attachments=None):
        old_enough = datetime.now(timezone.utc) - timedelta(days=365)
        return SimpleNamespace(
            guild=SimpleNamespace(id=guild_id),
            author=SimpleNamespace(id=user_id, created_at=old_enough),
            channel=SimpleNamespace(id=channel_id),
            content=content,
            mentions=mentions or [],
            attachments=attachments or [],
        )
    return _make

import services.automod_service as automod_module
from services.automod_service import AutoModService


def _patch_db(monkeypatch, guild_config_stub, *, blacklist=None, whitelist=None, scam_words=None):
    monkeypatch.setattr(automod_module, "get_or_create_guild_config", lambda guild_id: guild_config_stub)

    def fake_get_automod_list(guild_id, list_type):
        return {"blacklist": blacklist, "whitelist": whitelist, "scam_word": scam_words}.get(list_type)

    monkeypatch.setattr(automod_module, "get_automod_list", fake_get_automod_list)


async def test_channel_spray_does_not_cross_guild_boundaries(monkeypatch, guild_config_stub, make_message):
    """
    Bug corregido: USER_HISTORY estaba indexado solo por user_id, así que la
    actividad de un usuario en el Guild B se contaba como si fuera parte del
    Guild A. Aquí el mismo usuario escribe en 2 canales del Guild A y 1 canal
    del Guild B (3 canales "distintos" en total, pero solo 2 dentro de A) —
    no debe disparar "Ola de canales" en el Guild A.
    """
    _patch_db(monkeypatch, guild_config_stub)

    await AutoModService.analyze_message(
        make_message(guild_id=1, user_id=99, channel_id=101, content="mensaje uno")
    )
    await AutoModService.analyze_message(
        make_message(guild_id=2, user_id=99, channel_id=202, content="mensaje dos")
    )
    result = await AutoModService.analyze_message(
        make_message(guild_id=1, user_id=99, channel_id=103, content="mensaje tres")
    )

    assert not any("Ola de canales" in rule for rule in result["rules"])


async def test_channel_spray_triggers_within_same_guild(monkeypatch, guild_config_stub, make_message):
    """Control positivo: 3 canales distintos dentro del MISMO guild sí debe disparar la regla."""
    _patch_db(monkeypatch, guild_config_stub)

    await AutoModService.analyze_message(
        make_message(guild_id=1, user_id=55, channel_id=1, content="a")
    )
    await AutoModService.analyze_message(
        make_message(guild_id=1, user_id=55, channel_id=2, content="b")
    )
    result = await AutoModService.analyze_message(
        make_message(guild_id=1, user_id=55, channel_id=3, content="c")
    )

    assert any("Ola de canales" in rule for rule in result["rules"])


async def test_custom_blacklist_domain_uses_blacklist_score(monkeypatch, guild_config_stub, make_message):
    """
    Bug corregido: un dominio agregado a mano por un admin (/config automod_list
    add blacklist) siempre sumaba automod_score_shortener en vez de
    automod_score_blacklist_domain, salvo que además hubiera una redirección.
    """
    _patch_db(monkeypatch, guild_config_stub, blacklist=["phishing-eve-login.com"])

    message = make_message(
        guild_id=5, user_id=1, channel_id=10,
        content="cuidado con http://phishing-eve-login.com/login",
    )
    result = await AutoModService.analyze_message(message)

    assert any("lista negra del servidor" in rule for rule in result["rules"])
    assert not any("acortador" in rule for rule in result["rules"])
    assert result["score"] >= guild_config_stub.automod_score_blacklist_domain


async def test_default_shortener_still_uses_shortener_score(monkeypatch, guild_config_stub, make_message):
    """Regresión: un acortador genérico de la lista por defecto sigue sumando automod_score_shortener."""
    _patch_db(monkeypatch, guild_config_stub)

    async def fake_resolve_url(url):
        return url  # sin red real: simula que no hubo redirección

    monkeypatch.setattr(AutoModService, "resolve_url", fake_resolve_url)

    message = make_message(guild_id=5, user_id=1, channel_id=10, content="mira esto http://bit.ly/abc123")
    result = await AutoModService.analyze_message(message)

    assert any("acortador" in rule for rule in result["rules"])
    assert not any("lista negra del servidor" in rule for rule in result["rules"])

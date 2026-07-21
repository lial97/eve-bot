# Luna Bot

Bot de Discord modular para la comunidad **Hijos de la Luna** (EVE Online). Incluye moderación, música, prestigio, utilidades de EVE Online y perfiles de LoL/TFT/PUBG. Todo se activa o desactiva por módulos.

Usa **solo slash commands** (`/comando`). No hay comandos con prefijo `!`.

## Requisitos mínimos

- Python 3.10+
- FFmpeg (módulo de música)
- Tesseract OCR (AutoMod con imágenes)
- Token de Discord (`DISCORD_TOKEN` en `.env`)

Detalle completo: [documentacion/desarrollo/requerimientos-sistema.md](documentacion/desarrollo/requerimientos-sistema.md).

## Arranque rápido

Desde la raíz de este repositorio (`eve-bot/`):

```bash
# Dependencias (recomendado)
uv sync

# Crear proyecto-luna/.env con al menos:
# DISCORD_TOKEN=tu_token

# Arrancar
uv run python proyecto-luna/main.py
```

Con `pip` tradicional:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requerimientos.txt
python proyecto-luna/main.py
```

Guía paso a paso: [documentacion/desarrollo/guia-instalacion.md](documentacion/desarrollo/guia-instalacion.md).

## Documentación

Índice por audiencia: **[documentacion/README.md](documentacion/README.md)**

| Quieres… | Documento |
|----------|-----------|
| Usar comandos en Discord | [Manual de usuario](documentacion/usuario/manual-de-usuario.md) |
| Entender cómo está hecho | [Arquitectura](documentacion/desarrollo/arquitectura.md) |
| Desplegar en Oracle / producción | [Mantenimiento](documentacion/operaciones/guia-mantenimiento-bot.md) |
| Ver qué cambió | [Bitácora de versiones](documentacion/historial/bitacora-de-versiones.md) |

## Estructura del repo

```
eve-bot/
├── proyecto-luna/     # Código fuente del bot
├── documentacion/     # Guías e índices
├── pyproject.toml     # Dependencias (uv)
└── requerimientos.txt # Dependencias (pip)
```

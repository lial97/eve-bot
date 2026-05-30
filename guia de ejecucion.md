# Guía de Ejecución

## 1. Introducción

Este documento explica cómo preparar y ejecutar el bot de Discord de EVE Online desde el repositorio `eve-bot`.

## 2. Requisitos del sistema

- Python 3.10 o superior
- `ffmpeg` instalado en el sistema
- Acceso a la API de Discord con un bot registrado
- Opcional: clave de Anthropic para el módulo de `fit_advisor`

## 3. Configuración inicial

1. En la raíz del repositorio, asegúrate de tener `proyecto-luna/.env` con las variables necesarias.
2. Si no existe, crea el archivo `.env` en `proyecto-luna/`.

### Variables mínimas necesarias

```env
DISCORD_TOKEN=tu_token_de_discord
DATABASE_PATH=bot.db
EVE_REGION_JITA=10000002
```

### Variables opcionales importantes

```env
NEW_ACCOUNT_DAYS=7
INACTIVITY_DAYS=90
EVE_CORP_ID=123456789
ANTHROPIC_API_KEY=tu_api_key_anthropic
```

### Variables de canales y roles

```env
CHANNEL_BIENVENIDA=123456789012345678
CHANNEL_MOD_LOGS=123456789012345678
CHANNEL_VERIFICATION=123456789012345678
CHANNEL_KILLMAILS=123456789012345678
CHANNEL_ANNOUNCEMENTS=123456789012345678
CHANNEL_CONFIG_LOGS=123456789012345678
ROLE_VERIFIED=123456789012345678
ROLE_NOT_VERIFIED=123456789012345678
ROLE_INACTIVE=123456789012345678
ROLE_NEW_ACCOUNT=123456789012345678
```

## 4. Instalación de dependencias

Desde la carpeta raíz del proyecto:

```bash
cd /home/lila97/entorno-prueba/eve-bot
python -m venv venv
source venv/bin/activate
python -m pip install -r proyecto-luna/requerimientos.txt
```

Si el archivo `requerimientos.txt` no existe o está incompleto, instala al menos:

```bash
python -m pip install discord.py python-dotenv sqlalchemy aiohttp yt-dlp
```

Para el módulo de `fit_advisor` también instala:

```bash
python -m pip install anthropic
```

## 5. Arranque del bot

Desde la carpeta `proyecto-luna`:

```bash
cd /home/lila97/entorno-prueba/eve-bot/proyecto-luna
python main.py
```

### Qué hace el arranque

- Crea la base de datos SQLite si no existe
- Carga los módulos activos definidos en `modules.json`
- Conecta el bot a Discord con el token de `DISCORD_TOKEN`
- Sincroniza los slash commands con Discord al arrancar

## 6. Detener el bot

Presiona `Ctrl + C` en la terminal donde se ejecuta `python main.py`.

Si el bot sigue apareciendo online tras detenerlo, comprueba que no haya otro proceso antiguo ejecutándose:

```bash
ps -ef | grep -E 'python.*main.py|main.py' | grep -v grep
```

Si aparece un proceso, mátalo con:

```bash
kill <PID>
```

## 7. Ejecución de comandos y sincronización de slash commands

El bot usa comandos legacy (`!comando`) y también comandos slash.

- Los comandos slash se sincronizan cuando el bot se conecta.
- La primera vez que arranques el bot puede tardar unos minutos en aparecer en Discord.

## 8. Control de módulos

El archivo `modules.json` controla qué `cogs` se cargan.

- Activa o desactiva módulos desde `modules.json` con `enabled: true/false`.
- Reinicia el bot después de cambiar `modules.json`.
- También puedes usar comandos de administración para alternar módulos en caliente.

## 9. Troubleshooting

### 9.1 Token inválido

Si ves `401 Unauthorized` o `Improper token has been passed.`, revisa `DISCORD_TOKEN` en `proyecto-luna/.env`.

### 9.2 Módulo no cargado

Revisa `modules.json` para confirmar que el módulo está `enabled: true`. Luego reinicia el bot.

### 9.3 Slash commands no aparecen

- Espera un par de minutos después de arrancar el bot.
- Asegúrate de que no haya múltiples instancias del bot con el mismo token.

### 9.4 Error de permisos

El bot necesita permisos en Discord para:

- Leer mensajes
- Enviar mensajes
- Conectarse a voz (para `music`)
- Gestionar roles si usas verificación/roles automáticos

### 9.5 `ffmpeg` no instalado

Para la reproducción de audio, `ffmpeg` debe estar disponible en el sistema.

## 10. Mantenimiento

- Si agregas nuevos módulos al proyecto, actualiza `modules.json`.
- Si cambias variables de entorno, reinicia el bot.
- Si el bot no arranca, usa `python -m py_compile main.py` para verificar sintaxis.

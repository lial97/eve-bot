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

Recomendamos usar `uv` para una instalación rápida, pero también puedes usar `venv` estándar.

### Opción A: Usando uv (Recomendado)
Desde la raíz del proyecto:
```bash
uv sync
```

### Opción B: Usando venv estándar
Desde la raíz del proyecto:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r proyecto-luna/requerimientos.txt
```

## 5. Arranque del bot

### Opción A: Con uv
```bash
uv run python proyecto-luna/main.py
```

### Opción B: Con venv activado
```bash
python proyecto-luna/main.py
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

### 9.1 Módulo 'discord' no encontrado

Si ves un error tipo `ModuleNotFoundError: No module named 'discord'`, significa que el entorno virtual no está activado o no tiene las dependencias.

1. Asegúrate de estar en la raíz del proyecto (`eve-bot`).
2. Si usas `venv`, actívalo con `source .venv/bin/activate`.
3. Si usas `uv`, simplemente usa `uv run python proyecto-luna/main.py`.

### 9.2 Token inválido

Si ves `401 Unauthorized` o `Improper token has been passed.`, revisa `DISCORD_TOKEN` en `proyecto-luna/.env`.

### 9.3 Módulo no cargado

Revisa `modules.json` para confirmar que el módulo está `enabled: true`. Luego reinicia el bot.

### 9.4 Slash commands no aparecen

- Espera un par de minutos después de arrancar el bot.
- Asegúrate de que no haya múltiples instancias del bot con el mismo token.

### 9.4b Un mismo comando aparece DOS VECES en el selector "/"

Esto pasa si en algún momento se ejecutó `/sync <guild_id>` (por ejemplo `/sync current`)
en ese servidor. Ese modo copia todos los comandos globales como una versión local fija
del servidor (`copy_global_to` + `sync(guild=...)`), separada de la copia global que se
actualiza en cada arranque del bot. Desde ese momento, cada comando existe dos veces con
IDs distintos aunque se llamen igual.

Solución (una sola vez, en el servidor afectado):

```python
guild = discord.Object(id=ID_DEL_SERVIDOR)
bot.tree.clear_commands(guild=guild)
await bot.tree.sync(guild=guild)
```

Después, reinicia el bot para que la sincronización global de `main.py` quede como única
fuente de verdad. Evita usar `/sync <guild_id>` fuera de un servidor de pruebas, o límpialo
con el snippet de arriba antes de dejarlo en paz.

### 9.5 Error de permisos

El bot necesita permisos en Discord para:

- Leer mensajes
- Enviar mensajes
- Conectarse a voz (para `music`)
- Gestionar roles si usas verificación/roles automáticos

### 9.6 `ffmpeg` no instalado

Para la reproducción de audio, `ffmpeg` debe estar disponible en el sistema.

## 10. Mantenimiento

- Si agregas nuevos módulos al proyecto, actualiza `modules.json`.
- Si cambias variables de entorno, reinicia el bot.
- Si el bot no arranca, usa `python -m py_compile main.py` para verificar sintaxis.

# Bot Modular de EVE Online

Este es un bot modular de Discord para funciones de comunidad, moderación y EVE Online.
Cada funcionalidad se implementa como un módulo independiente que se activa o desactiva desde `modules.json`.

## Estructura del proyecto

- `main.py`: arranca el bot, carga los módulos activos y lee `modules.json`.
- `config.py`: lee las variables de entorno desde `.env`.
- `database.py`: define la base de datos SQLite y los modelos para prestigio y actividad.
- `modules.json`: controla qué cogs se cargan.
- `cogs/`: contiene los módulos del bot.
- `utils/`: funciones compartidas y helpers.

## Requisitos

- Python 3.10 o superior
- Discord.py 2.x
- `python-dotenv`
- `aiohttp`
- `yt-dlp`
- `ffmpeg` instalado en el sistema
- `SQLAlchemy`
- `anthropic` (solo si se usa el módulo `fit_advisor`)

Instala dependencias con:

```bash
python -m pip install -r requerimientos.txt
```

## Configuración

Crea un archivo `.env` en `proyecto-luna/bot-modular/` con las siguientes variables:

```env
DISCORD_TOKEN=tu_token_de_discord
DATABASE_PATH=bot.db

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

NEW_ACCOUNT_DAYS=7
INACTIVITY_DAYS=90

EVE_CORP_ID=123456789
EVE_REGION_JITA=10000002
ANTHROPIC_API_KEY=tu_api_key_anthropic
```

### Descripción de variables importantes

- `DISCORD_TOKEN`: token del bot de Discord.
- `CHANNEL_BIENVENIDA`: canal donde se envía el mensaje de bienvenida.
- `CHANNEL_MOD_LOGS`: canal donde el bot envía logs de moderación.
- `CHANNEL_VERIFICATION`: canal permitido para usuarios sin verificar.
- `CHANNEL_KILLMAILS`: canal donde se publican killmails de la corporación.
- `CHANNEL_ANNOUNCEMENTS`: canal donde se publican noticias de EVE.
- `CHANNEL_CONFIG_LOGS`: canal donde se registran cambios de configuración.
- `ROLE_VERIFIED`: rol de usuarios verificados.
- `ROLE_NOT_VERIFIED`: rol de usuarios pendientes de verificación.
- `ROLE_INACTIVE`: rol de miembros inactivos.
- `ROLE_NEW_ACCOUNT`: rol para cuentas nuevas / sospechosas.
- `NEW_ACCOUNT_DAYS`: número de días para considerar una cuenta nueva.
- `INACTIVITY_DAYS`: días de inactividad requeridos para marcar inactivo.
- `EVE_CORP_ID`: ID de corporación EVE para zKill.
- `EVE_REGION_JITA`: ID de región de Jita para precios de mercado.
- `ANTHROPIC_API_KEY`: clave de Anthropic para el comando `!fit`.

## Cómo ejecutar el bot

1. Sitúate en la carpeta del bot:

```bash
cd proyecto-luna/bot-modular
```

2. Activa tu entorno virtual (opcional pero recomendado):

```bash
python -m venv venv
source venv/bin/activate
```

3. Instala dependencias:

```bash
python -m pip install -r ../../requerimientos.txt
```

4. Ejecuta el bot:

```bash
python main.py
```

## Uso básico

- `!config`: muestra los módulos disponibles y su estado.
- `!config <módulo> enable`: activa un módulo.
- `!config <módulo> disable`: desactiva un módulo.
- `!modulos`: lista los módulos y su estado.
- `!recargar <módulo>`: recarga un módulo sin reiniciar el bot.

### Módulos principales

- `welcome`: bienvenida automática.
- `moderation`: anti-spam y control de usuarios sin verificar.
- `roles`: detecta inactividad y asigna `ROLE_INACTIVE`.
- `prestige`: sistema de prestigio y sanciones.
- `timestamps`: genera timestamps para Discord.
- `music`: reproducción de audio desde YouTube.
- `zkill`: notificaciones de zKillboard.
- `prices`: precios de mercado en Jita.
- `events_eve`: noticias de EVE Online.
- `fit_advisor`: sugerencias de fit con IA.

## Notas adicionales

- Después de cambiar `modules.json`, debes reiniciar el bot para que cargue el nuevo estado de módulos.
- Si usas `!config`, el cambio se escribe automáticamente en `modules.json`.
- No compartas tu `.env` ni tu token de Discord.

### Ejemplo de uso de `!config`

```env
DISCORD_TOKEN=tu_token_de_discord
DATABASE_PATH=bot.db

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

NEW_ACCOUNT_DAYS=7
INACTIVITY_DAYS=90

EVE_CORP_ID=123456789
EVE_REGION_JITA=10000002
ANTHROPIC_API_KEY=tu_api_key_anthropic
```

```bash
!config
```

```bash
!config welcome enable
```

```bash
!config moderation enable
```

```bash
!config roles enable
```

```bash
!config prestige enable
```

```bash
!config timestamps enable
```

```bash
!config music enable
```

```bash
!config zkill enable
```

```bash
!config prices enable
```

```bash
!config events_eve enable
```

```bash
!config fit_advisor enable
```

```bash
!config
```

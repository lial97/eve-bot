# Guía de Usuario

## 1. Introducción

Esta guía describe las funciones del bot de Discord y los comandos disponibles para usuarios y administradores.

## 2. Comandos de administración

### `/config` (slash)

- `/config show`: muestra la configuración actual del servidor.
- `/config channel`: configura canales específicos del bot.
  - Tipos disponibles: `welcome`, `mod_logs`, `verification`, `killmails`, `announcements`, `config_logs`.
- `/config role`: configura roles específicos.
  - Tipos disponibles: `verified`, `not_verified`, `inactive`, `new_account`.
- `/config module`: activa o desactiva módulos del bot.
  - Uso: seleccionar el módulo y elegir `Activar` o `Desactivar`.

### Alias en español

- `/ayuda`: alias de `/help`.
- `/estado`: alias de `/status`.

### Otros comandos administradores

- `/modulos`: muestra qué módulos están activados o desactivados.
- `/recargar <nombre_módulo>`: recarga un módulo sin reiniciar el bot.
- `/togglemodulo <nombre_módulo>`: cambia el estado del módulo en `modules.json`.

## 3. Comandos legacy

El bot todavía conserva comandos de prefijo `!` para compatibilidad:

- `!config`: muestra configuración.
- `!config channel <tipo> <id>`: cambia un canal por su ID.
- `!config role <tipo> <id>`: cambia un rol por su ID.
- `!config module <módulo> enable|disable`: activa o desactiva un módulo.
- `!modulos`: lista el estado de los módulos.
- `!recargar <módulo>`: recarga un módulo.
- `!togglemodulo <módulo>`: alterna el estado de un módulo.

## 4. Funcionalidades por módulo

### 4.1 welcome

- Envía un mensaje de bienvenida automático al canal configurado como `welcome_channel`.
- El mensaje pide al usuario que presente su personaje, rol en EVE, país y captura de pantalla de SP.

### 4.2 moderation

- Controla mensajes sospechosos y spam.
- Borra mensajes con enlaces de invitación, demasiadas menciones, demasiados `http`, o contenido sospechoso.
- Si un usuario tiene el rol `not_verified` y postea fuera del canal de verificación configurado, elimina el mensaje.
- Comandos:
  - `!verify <usuario>`: marca un usuario como verificado.
  - `!unverify <usuario>`: marca un usuario como no verificado.
  - `!warn <usuario> <razón>`: envía una advertencia al canal de moderación.

### 4.3 roles

- Registra la última actividad de cada usuario.
- Cada 24 horas revisa inactividad y asigna el rol configurado de inactivo si el usuario no envió mensajes en `INACTIVITY_DAYS`.
- Si un usuario vuelve a ser activo, elimina el rol de inactivo.
- Comando:
  - `!inactividad`: fuerza una revisión de inactividad manual.

### 4.4 prestige

- Suma puntos de prestigio por mensajes activos (cada minuto máximo).
- Mantiene los puntos en la base de datos.
- Comandos:
  - `!prestigiodown <usuario> [razón]`: penaliza a un usuario y puede expulsarlo si alcanza el umbral.
  - `!prestigio [usuario]`: muestra los puntos de prestigio de un usuario.
  - `!rankprestigio`: muestra el ranking de prestigio top 10.

### 4.5 timestamps

- Convierte fechas a formato de Discord.
- Comando:
  - `!timestamp <fecha>` o `!ts <fecha>`
- Acepta formatos ISO, timestamps Unix y fechas con espacios.
- Devuelve varias versiones del timestamp de Discord.

### 4.6 music

- Reproduce audio desde YouTube usando `yt-dlp` y `ffmpeg`.
- Gestiona cola de reproducción por servidor.
- Comandos:
  - `!join`: el bot entra al canal de voz del autor.
  - `!leave`: el bot sale del canal de voz y limpia la cola.
  - `!play <texto>`: busca y reproduce una canción.
  - `!skip`: salta la canción actual.
  - `!stop`: detiene la reproducción y borra la cola.
  - `!queue`: muestra la cola pendiente.

### 4.7 prices

- Consulta precios de mercado de EVE Online en Jita.
- Comando:
  - `!precio <nombre_item>`
- Usa `utils/eve_api.py` y ESI para buscar tipo de item y órdenes de mercado.
- Muestra mejor compra, mejor venta y promedios.

### 4.8 zkill

- Publica killmails recientes de la corporación configurada en `EVE_CORP_ID`.
- Revisa zKillboard cada minuto.
- Comando:
  - `!zkill`: fuerza una comprobación manual.

### 4.9 events_eve

- Consulta noticias oficiales de EVE Online cada 6 horas.
- Publica artículos nuevos en el canal `announcements_channel`.
- Extrae el RSS de los feeds oficiales de EVE.

### 4.10 fit_advisor

- Genera recomendaciones de fit usando la API de Anthropic.
- Comando:
  - `!fit <nave> <actividad>`
- Requiere `ANTHROPIC_API_KEY` y la librería `anthropic`.

## 5. Ejemplos de uso

### Ver la configuración del servidor

- Slash: `/config show`
- Legacy: `!config`

### Cambiar el canal de bienvenida

- Slash: `/config channel channel_type: welcome destination: #canal-bienvenida`

### Configurar un rol de verificado

- Slash: `/config role role_type: verified target_role: @Verificado`

### Revisar módulos activos

- Slash: `/modulos`
- Legacy: `!modulos`

### Reproducir música

- `!join`
- `!play tanda del valor final del item` (por ejemplo `!play Never Gonna Give You Up`)

### Obtener ayuda

- Slash: `/help`
- Slash alias: `/ayuda`

## 6. Notas de usuario

- Si el bot no responde a slash commands inmediatamente, prueba a esperar unos minutos o reiniciar el bot.
- El bot usa tanto slash commands como comandos con `!` para mantener compatibilidad.
- Para comandos de configuración, los valores de canal y rol pueden configurarse con selección visual en la interfaz slash.

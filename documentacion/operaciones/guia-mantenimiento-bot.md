# Guía de Mantenimiento — Luna Bot en producción (Oracle Cloud)

Reconstruida a partir de los incidentes reales documentados en
[`../historial/bitacora.md`](../historial/bitacora.md) (julio 2026). Si algo
aquí y la bitácora no coinciden, la bitácora tiene el detalle completo del
incidente original — esta guía es el resumen operativo.

## 1. Dónde vive el bot

| Ítem | Valor |
|---|---|
| Host | VM de Oracle Cloud (nombre interno visto en logs: `lunabot-vnic`) |
| Ruta del repo en el servidor | `~/luna-bot/eve-bot/` |
| Servicio | systemd, unidad `lunabot` |
| Rama que se despliega | `server-oracle` |
| IP / credenciales de acceso SSH | No están en este documento — usa tu propio registro de acceso. |

## 2. Regla de oro: nunca editar código en el servidor

**Solo se edita en tu PC → `git push` → en el servidor `git pull`.**

Esto no es una preferencia de estilo: un incidente real (13 de julio de 2026)
dejó el servidor con cambios locales sin commitear en
`utils/command_sync.py` (logs de debug añadidos a mano) que bloquearon
`git pull` con:

```
error: Your local changes to the following files would be overwritten by merge:
        proyecto-luna/utils/command_sync.py
Please commit your changes or stash them before you merge.
```

La única excepción real es `proyecto-luna/modules.json`: como qué módulos
están activos en producción puede diferir de lo que hay en el repo (ver
sección 4), es habitual que tenga cambios locales en el servidor. Todo lo
demás debe llegar por `git pull`.

### Si `git pull` se bloquea por cambios locales en el servidor

```bash
cd ~/luna-bot/eve-bot

# 1. Respaldo por si acaso
cp proyecto-luna/modules.json ~/modules.json.backup

# 2. Descartar cambios locales en archivos que NO sean modules.json
git restore proyecto-luna/utils/command_sync.py   # o el archivo que bloquee

# 3. Guardar modules.json aparte (si tiene cambios de producción)
git stash push -m "modules prod" proyecto-luna/modules.json

# 4. Traer el código nuevo
git pull origin server-oracle

# 5. Recuperar modules.json de producción
git stash pop

# 6. Reiniciar
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

## 3. Flujo de despliegue estándar

```bash
# En tu PC (rama server-oracle)
git add .
git commit -m "descripción del cambio"
git push origin server-oracle

# En el servidor Oracle
cd ~/luna-bot/eve-bot
git status                      # debe estar limpio o solo modules.json modificado
git stash push -m "modules" proyecto-luna/modules.json   # solo si modules.json tiene cambios locales
git pull origin server-oracle
git stash pop                   # recuperar modules.json de producción
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

En el arranque, los logs deben mostrar (en este orden):

```
INFO:root:Bot conectado como <nombre del bot>
INFO:utils.command_sync:Comandos globales eliminados de Discord: <N>
INFO:root:Comandos filtrados por módulo sincronizados en <X> servidores.
```

Si `<N>` es alto (decenas), el borrado puede tardar varios minutos — la API
de Discord borra los comandos globales uno por uno. En reinicios posteriores
`<N>` debería ser bajo o `0`.

## 4. `modules.json`: repo vs. servidor

`modules.json` controla qué cogs se **cargan al arrancar el proceso**
(distinto de `/togglemodulo`, que activa/desactiva un módulo **por
servidor** en caliente, vía base de datos). Si en algún momento se cambió un
módulo directamente en el `modules.json` del servidor sin pasar por el repo
(ha pasado — ver bitácora, entrada "eve_online habilitado globalmente"),
replica ese mismo cambio en el repo lo antes posible para que no se pierda
ni se revierta en el próximo `git pull` / stash pop.

## 5. Comandos de sync — cuál usar y cuándo

| Comando | Cuándo usarlo | Cuándo NO usarlo |
|---|---|---|
| `/togglemodulo <módulo>` / `/config module` | Uso normal: ya re-sincroniza el servidor solo | — |
| `/limpiarsync` o `/sync guild_id:current` | Comandos duplicados o incorrectos en **un** servidor | Después de cada `/togglemodulo` (es redundante) |
| `/sync` (sin parámetros) | Emergencia: borra comandos globales + re-sincroniza **todos** los servidores | Uso rutinario — es lento y consume cuota (ver sección 6) |

Reiniciar el bot (`systemctl restart lunabot`) ya borra los globales que
queden y re-sincroniza todo automáticamente — no hace falta `/sync` manual
después de un restart.

## 6. Límite crítico: 200 creaciones de comandos por día (toda la app)

Descubierto en un diagnóstico en vivo el 22 de julio de 2026. El error real
detrás de bloqueos persistentes de `/sync` no siempre es el rate-limit de
minutos que ya maneja el candado de `sync_guild_commands` (5 min de
timeout) — puede ser este, mucho más severo:

```
discord.errors.HTTPException: 429 Too Many Requests (error code: 30034):
Max number of daily application command creates has been reached (200)
```

Discord limita a **200 "creaciones" de comandos por día, para toda la
aplicación** (no por servidor). Cada reinicio del bot y cada `/sync` manual
sin parámetros suma intentos contra esa cuota. Si un servidor concreto
empieza a devolver 429 repetidamente incluso después de esperar el tiempo
que Discord indica en la respuesta, **no sigas reintentando ni reiniciando**
— eso consume más cuota y no ayuda. Los demás servidores normalmente siguen
sanos; espera a que Discord resetee la cuota diaria (no es algo que el
código controle) antes de volver a tocar `/sync` o reiniciar por esa causa.

**Verificación con la API de Discord** (requiere `$TOKEN` y `$APP_ID` del bot):

```bash
# Comandos globales — debe ser [] (vacío) si el bot está sano
curl -s -H "Authorization: Bot $TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/commands" | python3 -m json.tool

# Comandos de un guild concreto
curl -s -H "Authorization: Bot $TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/guilds/$GUILD_ID/commands" \
  | python3 -c "import sys,json; print([c['name'] for c in json.load(sys.stdin)])"
```

## 7. Música (YouTube) en Oracle Cloud

Una IP de datacenter (a diferencia de una IP residencial) hace que YouTube
exija con más frecuencia "Sign in to confirm you're not a bot" y devuelva
`403 Forbidden` al intentar streamear. La solución en producción usa:

| Componente | Rol |
|---|---|
| `YTDL_COOKIEFILE` (`.env`) | Ruta a un `cookies.txt` exportado de una cuenta de YouTube dedicada |
| `YTDL_DENO_PATH` (`.env`) | Ruta al binario de `deno` — yt-dlp lo usa para resolver el challenge JS de YouTube |
| Descarga a disco | El bot descarga el audio completo antes de reproducir (no streamea la URL directa) — más lento al iniciar, pero evita el 403 de URLs firmadas atadas a la sesión |

**Antes de asumir que algo está mal en el código**, confirma en el servidor:

```bash
ls -la "$(grep YTDL_COOKIEFILE proyecto-luna/.env | cut -d= -f2)"   # el cookies.txt debe existir
which deno || ls -la "$(grep YTDL_DENO_PATH proyecto-luna/.env | cut -d= -f2)"
ffmpeg -version   # debe funcionar en el mismo usuario/contexto que corre el servicio systemd
```

Si el servicio systemd no hereda el `PATH` de tu shell interactiva, `deno` y
`ffmpeg` deben referenciarse con ruta absoluta en `.env` (`YTDL_DENO_PATH`) o
en la unidad de systemd, no asumir que están en el `PATH`.

### Checklist cuando `/play` falla

1. `sudo journalctl -u lunabot -n 100 --no-pager | grep -i "yt-dlp\|403\|sign in"` — ¿qué error exacto da yt-dlp?
2. ¿Sigue existiendo el `cookies.txt` de la ruta en `.env`? YouTube rota las cookies de sesión — si empezaron a fallar de nuevo tras funcionar bien, casi siempre es esto.
3. Renovar cookies: exportar de nuevo desde la cuenta dedicada, subir el archivo, **no navegar YouTube con esa cuenta** entre exportación y subida (invalida la sesión).
4. ¿`deno` sigue en la ruta configurada? (`which deno` puede devolver una ruta distinta a la de `.env` si se reinstaló).
5. Revisar `/tmp/lunabot_music/` (o el `MUSIC_CACHE_DIR` configurado) por si quedaron archivos huérfanos de un crash a mitad de descarga — se limpian solos tras cada reproducción, pero un crash puede dejar restos que valga la pena purgar manualmente si el disco se llena.
6. Mantener `yt-dlp` actualizado — YouTube cambia su challenge con frecuencia y versiones viejas de yt-dlp dejan de poder resolverlo.

## 8. Verificación rápida post-despliegue

```bash
# ¿El servidor corre el mismo commit que el repo local?
git -C ~/luna-bot/eve-bot rev-parse HEAD    # (en el servidor, por SSH)
git rev-parse HEAD                          # (en tu PC)
# Deben coincidir.
```

```
/ayuda    → confirma que los comandos esperados aparecen
/modulos  → confirma el estado activo/inactivo de cada módulo
/estado   → confirma que el bot ve el servidor correctamente
```

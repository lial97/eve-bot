# Bitácora de cambios — Luna Bot

Registro detallado de cada modificación al código, con contexto, motivo y pasos de verificación.
Complementa a `bitacora-de-versiones.md` (resumen por versión).

Índice de documentación: [`../README.md`](../README.md).

---

## 2026-07-13 — Eliminar enable/disable redundantes por módulo

### Motivo

Tras el fix de sync por guild (comandos solo visibles si el módulo está activo),
los comandos `enable`/`disable` **dentro** de cada módulo quedaron redundantes y
a veces peligrosos:

- Si el módulo está **apagado**, esos comandos **no aparecen** → no sirven para
  reactivar.
- Si el módulo está **encendido**, duplican `/togglemodulo` / `/config module`.
- Algunos (`/prestige enable`, `/lunagg enable`) cambiaban la DB **sin** llamar a
  `sync_guild_commands`, dejando el autocompletado de Discord desincronizado.

### Criterio elegido (versión “simple”)

Un solo interruptor de módulo por servidor: `GuildModule` vía `/togglemodulo`.

| Sistema | Regla nueva |
|---------|-------------|
| Bienvenida | Envía si módulo ON **y** hay `welcome_channel` (sin `welcome_enabled`) |
| Prestigio | Puntúa si módulo ON (sin `prestige_enabled`) |
| LunaGG | Solo `/lol`, `/tft`, `/pubg`; sin grupo `/lunagg` |
| AutoRole | Se **mantiene** `/autorole disable` (limpia el rol, no apaga el módulo) |

Las columnas `welcome_enabled` y `prestige_enabled` **siguen en** `database.py`
(esquema legacy) pero **ya no se leen ni escriben** en el flujo activo.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/welcome.py` | Quitados `/welcome enable\|disable`. `on_member_join` solo mira canal. `/welcome reset` limpia `welcome_channel` + mensaje. |
| `cogs/prestige.py` | Quitados `/prestige enable\|disable`. `on_message` solo mira `is_module_enabled`. Queda `/prestige status`. |
| `cogs/lunaGG.py` | Eliminado grupo `lunagg_admin`. `interaction_check` simplificado (sin bypass). |
| `cogs/admin.py` | `/config show` ya no muestra “Bienvenida Activa” / “Prestigio Activo”. Helper legado `_show_config` alineado. |
| `documentacion/usuario/manual-de-usuario.md` | Documentación de comandos actualizada. |

### Comandos canónicos para activar/desactivar módulos

```
/togglemodulo <módulo>
/config module <módulo> enable|disable
/modulos
```

### Efecto en datos existentes (migración de comportamiento)

| Antes | Después del deploy |
|-------|--------------------|
| Módulo welcome ON, canal OK, `welcome_enabled=0` | **Empieza a enviar** bienvenidas |
| Módulo prestige ON, `prestige_enabled=0` | **Empieza a sumar** puntos por mensaje |
| Sin canal de bienvenida | Sigue sin enviar (correcto) |
| Módulo OFF vía `/togglemodulo` | Sin cambio; comandos ocultos |

### Verificación post-deploy

1. Reiniciar bot → `on_ready()` re-sincroniza guilds.
2. `/togglemodulo welcome off` → desaparecen `/welcome …`.
3. `/togglemodulo welcome on` → vuelven; **no** deben existir `enable`/`disable`.
4. `/welcome set_channel` + join de prueba → mensaje enviado.
5. Mismo patrón con `prestige` y `lunagg` (`/lol` etc. sin `/lunagg`).
6. `/autorole disable` sigue quitando el rol configurado.
7. `/config show` sin campos de flags viejos.
8. Si un cliente muestra comandos fantasma → `/limpiarsync`.

### Estado

Implementado en rama `server-oracle` (pendiente de commit/deploy a Oracle).

---

## 2026-07-13 — Fix: comandos de módulos desactivados seguían apareciendo en `/`

### Problema reportado

En servidores donde un módulo estaba desactivado (ej. `lunagg` en **Naisha**), los comandos
(`/lol`, `/tft`, `/pubg`, `/lunagg`) seguían apareciendo en el autocompletado de Discord.

Los logs mostraban que el sync por servidor funcionaba correctamente:

```
[sync-debug] Naisha: sync final subió 39 comandos: [... sin lol/tft/pubg/lunagg ...]
```

Tampoco se resolvía cerrando sesión, borrando caché ni usando incógnito.

### Causa raíz

Discord muestra en el autocompletado de `/` la **unión** de:

1. Comandos **globales** (registrados con `bot.tree.sync()` sin guild)
2. Comandos **por servidor** (registrados con `bot.tree.sync(guild=guild)`)

El flujo anterior en `main.py` hacía esto al arrancar:

1. `bot.tree.sync()` → subía **todos** los comandos (~46) como globales
2. `sync_guild_commands()` → subía una copia filtrada por módulos para cada guild

Quitar un comando de la copia del guild **no elimina** su registro global. Por eso seguían
apareciendo aunque el log del guild fuera correcto.

Además, `/sync` sin `guild_id` volvía a llamar `bot.tree.sync()` global, revirtiendo el
filtrado si un admin lo usaba.

### Solución implementada

**Estrategia:** dejar de registrar comandos globales en Discord. Los comandos viven en el
árbol en memoria (para que `copy_global_to` funcione), pero en la API de Discord solo existen
como comandos **por guild**, filtrados según módulos activos.

---

### Paso 1 — Nueva función `clear_global_commands()` en `utils/command_sync.py`

**Qué hace:** elimina todos los slash commands globales de Discord usando la API HTTP
(`get_global_commands` + `delete_global_command`).

**Por qué HTTP y no `bot.tree.clear_commands()` + `sync()`:**

- `bot.tree.clear_commands()` sin guild vacía el árbol **en memoria**
- Sin árbol en memoria, `copy_global_to(guild)` no tiene nada que copiar
- La API HTTP borra solo en Discord, sin tocar la memoria local del bot

**Código añadido:**

```python
async def clear_global_commands(bot) -> int:
    global_cmds = await bot.http.get_global_commands(bot.application_id)
    for cmd in global_cmds:
        await bot.http.delete_global_command(bot.application_id, cmd["id"])
    return len(global_cmds)
```

---

### Paso 2 — Cambio en `main.py` → `on_ready()`

**Antes:**

```python
synced = await bot.tree.sync()          # ← registraba ~46 comandos GLOBALES
for guild in bot.guilds:
    await sync_guild_commands(bot, guild)
```

**Después:**

```python
removed = await clear_global_commands(bot)  # ← borra globales de Discord
for guild in bot.guilds:
    await sync_guild_commands(bot, guild) # ← solo comandos filtrados por guild
```

**Efecto al reiniciar el bot:**

1. Se eliminan los comandos globales que quedaron de arranques anteriores
2. Cada servidor recibe solo los comandos de sus módulos activos
3. El autocompletado de `/` ya no muestra comandos de módulos desactivados

---

### Paso 3 — Cambio en `cogs/admin.py` → comando `/sync`

**Antes (sin `guild_id`):**

```python
synced = await self.bot.tree.sync()  # ← volvía a registrar todo globalmente
```

**Después (sin `guild_id`):**

```python
removed = await clear_global_commands(self.bot)
for guild in self.bot.guilds:
    await sync_guild_commands(self.bot, guild)
```

**Comportamiento actual de `/sync`:**

| Uso | Acción |
|-----|--------|
| `/sync` (sin parámetros) | Borra globales + re-sincroniza **todos** los servidores |
| `/sync guild_id:current` | Re-sincroniza solo el servidor actual |
| `/sync guild_id:<id>` | Re-sincroniza un servidor específico por ID |

`/limpiarsync` y `/togglemodulo` / `/config module` no cambiaron: ya llamaban a
`sync_guild_commands()` correctamente.

---

### Archivos modificados

| Archivo | Cambio |
|---------|--------|
| `proyecto-luna/utils/command_sync.py` | Añadida `clear_global_commands()` |
| `proyecto-luna/main.py` | `on_ready()` ya no hace sync global; borra globales y sync por guild |
| `proyecto-luna/cogs/admin.py` | `/sync` sin guild_id ya no registra comandos globales |

---

### Cómo verificar que funciona

#### 1. Reiniciar el bot

```bash
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

Buscar en logs:

```
Comandos globales eliminados de Discord: <N>
Comandos filtrados por módulo sincronizados en <X> servidores.
```

`<N>` debería ser > 0 la primera vez (limpia los globales viejos). En reinicios
posteriores puede ser 0 si ya no quedan globales.

#### 2. Probar en Discord

En un servidor con un módulo desactivado (ej. `lunagg` en Naisha):

- Escribir `/lo` → **no** debería aparecer `/lol`
- Escribir `/tft`, `/pubg` → tampoco deberían aparecer

#### 3. Verificación por API (opcional, definitiva)

```bash
# Comandos globales — debe devolver [] (lista vacía)
curl -s -H "Authorization: Bot $DISCORD_TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/commands" | jq length

# Comandos del guild — debe coincidir con los del log (ej. 39 para Naisha)
curl -s -H "Authorization: Bot $DISCORD_TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/guilds/$GUILD_ID/commands" | jq '[.[].name]'
```

#### 4. Probar toggle de módulo

1. `/togglemodulo lunagg` para activar
2. Comprobar que `/lol` aparece
3. `/togglemodulo lunagg` para desactivar
4. Comprobar que `/lol` desaparece (puede tardar unos segundos)

---

### Notas técnicas

- **Límite de Discord:** hasta 100 comandos por guild. Con ~46 comandos máximos y pocos
  servidores, no hay problema.
- **DMs:** los comandos solo-guild no aparecen en mensajes directos con el bot. El diseño
  actual del bot es orientado a servidores.
- **Servidores nuevos:** `on_guild_join` ya llama a `sync_guild_commands()`; no necesitan
  comandos globales.
- **Nuevos módulos:** seguir añadiendo el mapeo en `MODULE_COG_NAMES` dentro de
  `command_sync.py` o sus comandos no se filtrarán al desactivar el módulo.

---

### Despliegue en producción (Oracle / lunabot-vnic)

1. Subir los 3 archivos modificados al servidor
2. `sudo systemctl restart lunabot`
3. Revisar `journalctl -u lunabot -f` para confirmar eliminación de globales
4. Probar en Discord en el servidor afectado

Si tras el reinicio los comandos siguen apareciendo, ejecutar `/sync` sin parámetros una vez
(desde un servidor donde seas admin) para forzar limpieza global + re-sync de todos los guilds.

---

## 2026-07-13 (tarde) — Incidente: `/sync` deshizo el filtrado (código viejo en producción)

### Qué pasó (línea de tiempo real)

| Hora | Acción | Resultado |
|------|--------|-----------|
| 0:43 | `/togglemodulo eve_online` | Log: sync subió **28** comandos (sin zkill/precio/fit) — **correcto** |
| 0:43 | `/togglemodulo music` | Log: sync subió **21** comandos (sin join/play/skip…) — **correcto** |
| 0:44 | `/sync` sin parámetros | Bot respondió: *"Se han sincronizado **46 comandos globalmente**"* — **esto deshizo todo** |

### Por qué el mensaje de `/sync` es la prueba clave

El código **nuevo** (con el fix) responde así:

```
✅ Eliminados N comandos globales. Re-sincronizados X servidores según sus módulos activos.
```

El mensaje que recibiste:

```
✅ Se han sincronizado 46 comandos globalmente. La propagación puede tardar hasta 1 hora.
```

…es del código **viejo**. Eso significa que el servidor Oracle (`lunabot-vnic`) **aún no tiene desplegados**
los archivos modificados (`main.py`, `admin.py`, `command_sync.py` con `clear_global_commands`).

Al ejecutar `/sync` con el código viejo, el bot volvió a registrar los **46 comandos globales** en Discord.
Eso hace reaparecer `/play`, `/zkill`, etc. en todos los servidores, aunque el sync por guild estuviera bien.

### Confirmación oficial de Discord (sí se puede hacer lo que quieres)

Documentación y respuesta de staff de Discord ([issue #3885](https://github.com/discord/discord-api-docs/issues/3885)):

- Los comandos **globales** y **por guild** se almacenan **por separado** (límite 100 cada uno).
- Si existen **ambos** en un servidor, **los dos aparecen** en el autocompletado de `/`.
- Para que un comando **no aparezca** en un servidor concreto, **no debe existir ni global ni en ese guild**.

Por tanto, tu objetivo (cada servidor ve solo los módulos activos) **sí es posible**, pero **solo** si:

1. **Cero comandos globales** en Discord.
2. **Solo comandos por guild**, filtrados según módulos activos (lo que ya hace `sync_guild_commands`).

No es una limitación de la API: el filtrado por guild funciona (tus logs con 21 comandos lo demuestran).
El problema fue volver a subir los 46 globales con `/sync` del código antiguo.

### Archivos que deben estar en el servidor

Ruta en Oracle: `~/luna-bot/eve-bot/proyecto-luna/`

| Archivo | Debe contener |
|---------|----------------|
| `utils/command_sync.py` | función `clear_global_commands()` |
| `main.py` | `clear_global_commands(bot)` en `on_ready`, **sin** `bot.tree.sync()` global |
| `cogs/admin.py` | `/sync` sin guild_id llama a `clear_global_commands`, no a `tree.sync()` global |

Verificación rápida en el servidor:

```bash
grep -n "clear_global_commands\|Se han sincronizado.*globalmente" \
  ~/luna-bot/eve-bot/proyecto-luna/main.py \
  ~/luna-bot/eve-bot/proyecto-luna/cogs/admin.py \
  ~/luna-bot/eve-bot/proyecto-luna/utils/command_sync.py
```

- Debe aparecer `clear_global_commands` en los tres archivos.
- **No** debe aparecer `Se han sincronizado.*globalmente` en `admin.py`.

### Pasos de despliegue correctos

```bash
# 1. En tu máquina local: subir cambios (git push o scp los 3 archivos)

# 2. En el servidor Oracle:
cd ~/luna-bot/eve-bot
git pull   # o copiar manualmente los archivos

# 3. Reiniciar
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

En los logs del arranque debe aparecer:

```
Comandos globales eliminados de Discord: <número>
Comandos filtrados por módulo sincronizados en 6 servidores.
```

**No uses `/sync` hasta confirmar el mensaje nuevo.** Si ya lo usaste con código viejo, tras desplegar
el fix y reiniciar, el arranque borrará los globales otra vez.

### Prueba definitiva (API de Discord)

```bash
# Globales — debe ser [] (vacío)
curl -s -H "Authorization: Bot $TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/commands" | python3 -m json.tool

# Guild "No soy Alex" — debe listar ~21 comandos (sin play, zkill, etc.)
curl -s -H "Authorization: Bot $TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/guilds/$GUILD_ID/commands" \
  | python3 -c "import sys,json; print([c['name'] for c in json.load(sys.stdin)])"
```

Si el primer curl devuelve 46 comandos pero el guild devuelve 21, el autocompletado seguirá mostrando
los 46 hasta que borres los globales (con el fix desplegado + reinicio).

---

## 2026-07-13 — Despliegue bloqueado: cambios locales en el servidor

### Síntoma

`git pull origin server-oracle` falló con:

```
error: Your local changes to the following files would be overwritten by merge:
        proyecto-luna/utils/command_sync.py
Please commit your changes or stash them before you merge.
```

El servidor seguía en commit `d032950` (sin el fix). El `grep` seguía mostrando el mensaje viejo de `/sync`.

### Causa

En Oracle se editaron archivos **directamente en el servidor** (sin commit):

- `proyecto-luna/utils/command_sync.py` — logs `[sync-debug]` añadidos a mano
- `proyecto-luna/modules.json` — posible config de producción

Git no puede hacer `pull` sin pisar esos cambios.

### Solución en el servidor (copiar y pegar)

```bash
cd ~/luna-bot/eve-bot

# 1. Respaldo por si acaso
cp proyecto-luna/modules.json ~/modules.json.backup
cp proyecto-luna/utils/command_sync.py ~/command_sync.py.backup

# 2. Descartar el command_sync.py del servidor (el del repo ya trae fix + debug)
git restore proyecto-luna/utils/command_sync.py

# 3. Guardar modules.json aparte un momento
git stash push -m "modules prod" proyecto-luna/modules.json

# 4. Traer el código nuevo
git pull origin server-oracle

# 5. Recuperar modules.json de producción
git stash pop

# 6. Verificar que el fix está
git log -1 --oneline
# Debe mostrar: 32c6d07 o posterior

grep -n "clear_global_commands" \
  proyecto-luna/main.py \
  proyecto-luna/cogs/admin.py \
  proyecto-luna/utils/command_sync.py

# 7. Reiniciar
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

### Regla para el futuro

**No editar código en el servidor.** Solo en tu PC → `git push` → en Oracle `git pull`.

Si necesitas cambiar `modules.json` en producción, hazlo en el repo o documenta el cambio y haz commit en una rama de deploy.

---

## 2026-07-13 — Despliegue exitoso en producción (cerrado)

### Resultado del despliegue

Tras resolver el conflicto de `git pull`, el servidor quedó en commit `32c6d07` con el fix activo.

**Verificación en disco:**

```
32c6d07 (HEAD -> server-oracle, origin/server-oracle) docs: bitácora del fix...
proyecto-luna/main.py:18:from utils.command_sync import clear_global_commands, sync_guild_commands
proyecto-luna/main.py:62:        removed = await clear_global_commands(bot)
proyecto-luna/cogs/admin.py:37:from utils.command_sync import clear_global_commands, sync_guild_commands
proyecto-luna/cogs/admin.py:431:                removed = await clear_global_commands(self.bot)
proyecto-luna/utils/command_sync.py:27:async def clear_global_commands(bot) -> int:
```

### Logs de arranque confirmados (lunabot-vnic)

```
Jul 13 06:00:42  INFO:root:Bot conectado como LUNA BOT#0861
Jul 13 06:03:49  INFO:utils.command_sync:Comandos globales eliminados de Discord: 46
Jul 13 06:03:49  INFO:root:Comandos globales eliminados de Discord: 46. El autocompletado de / queda definido solo por cada servidor.
Jul 13 06:03:52  INFO:root:Comandos filtrados por módulo sincronizados en 6 servidores.
```

**Nota:** el borrado de 46 globales tardó ~3 minutos (06:00:42 → 06:03:49) porque la API elimina
cada comando de forma individual. En reinicios futuros el número será `0` o muy bajo y el arranque
será mucho más rápido.

### Estado final

| Ítem | Estado |
|------|--------|
| Comandos globales en Discord | **0** (46 eliminados en primer arranque con fix) |
| Sync por guild (6 servidores) | **OK** |
| Filtrado por módulos desactivados | **OK** |
| Código en producción | **Actualizado** (`server-oracle` @ `32c6d07`) |
| Incidencia | **Cerrada** |

### Commits involucrados

| Commit | Descripción |
|--------|-------------|
| `1ac1c93` | Fix: `clear_global_commands()`, cambios en `main.py` y `admin.py` |
| `32c6d07` | Documentación inicial de la bitácora |

---

## Guía operativa — qué usar en el día a día

### Comandos que SÍ usas normalmente

| Comando | Para qué |
|---------|----------|
| `/togglemodulo <módulo>` | Activar/desactivar un módulo en el servidor actual |
| `/config module <módulo> enable\|disable` | Igual, con acción explícita |
| `/modulos` | Ver qué módulos están activos o inactivos |

`/togglemodulo` y `/config module` **ya re-sincronizan** los comandos de ese servidor
automáticamente. No hace falta ejecutar nada más después.

Al **reiniciar el bot** (`systemctl restart lunabot`), `on_ready()` borra globales (si quedan)
y sincroniza todos los servidores. Tampoco hace falta `/sync` manual.

### Comandos de mantenimiento (solo si hay problema)

| Comando | Cuándo usarlo | Cuándo NO usarlo |
|---------|---------------|------------------|
| `/limpiarsync` | Comandos duplicados o lista incorrecta en **un** servidor | Después de cada `/togglemodulo` |
| `/sync guild_id:current` | Igual que limpiarsync: re-sync de **este** servidor | Uso rutinario |
| `/sync` (sin parámetros) | Emergencia: borrar globales + re-sync de **todos** los servidores | Uso diario; es lento (~3 min si hay globales) |

### Flujo recomendado

```
Uso normal:        /togglemodulo  o  /config module
Un servidor raro:  /limpiarsync
Todo el bot raro:  /sync  (sin parámetros) + reinicio si persiste
Despliegue nuevo:  git pull → systemctl restart lunabot → revisar journalctl
```

---

## Flujo de despliegue estándar (para futuros cambios)

```bash
# En PC local (rama server-oracle)
git add .
git commit -m "descripción del cambio"
git push origin server-oracle

# En servidor Oracle
cd ~/luna-bot/eve-bot
git status                    # debe estar limpio o solo modules.json modificado
git stash push -m "modules" proyecto-luna/modules.json   # si modules.json está modificado
git pull origin server-oracle
git stash pop                 # recuperar modules.json de producción
grep -n "clear_global_commands" proyecto-luna/main.py   # u otra verificación según el cambio
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

**Reglas:**

1. No editar `.py` directamente en el servidor.
2. No usar `/sync` con código viejo (mensaje *"46 comandos globalmente"* = código antiguo).
3. `modules.json` puede diferir en producción; usar `stash` antes del pull si está modificado.

---

## Resumen ejecutivo del incidente

**Problema:** comandos de módulos desactivados seguían en el autocompletado de `/`.

**Causa:** coexistían comandos globales (~46) y comandos por guild filtrados. Discord muestra
la unión de ambos. `/sync` con código viejo volvía a registrar los globales.

**Solución:** eliminar comandos globales de Discord y usar solo sync por guild filtrado por módulo.

**Despliegue:** bloqueado inicialmente por cambios locales en el servidor; resuelto con
`git restore` + `git stash` + `git pull`. Confirmado en producción el 13/07/2026 ~06:03 UTC.

**Estado:** ✅ **Resuelto y verificado en producción.**

---

## 2026-07-13 — Mejora de mensajes en canales de logs

### Problema

Los embeds de log mostraban IDs numéricos de Discord visibles para todos:

```
Usuario
@Alex (553300548271472666)
```

Esto se veía poco profesional y repetía información (la descripción ya mencionaba al usuario).

### Causa

`LoggingService.log_action()` añadía siempre:

```python
embed.add_field(name="Usuario", value=f"{member.mention} ({member.id})")
```

Todos los módulos que pasaban `member=` heredaban ese formato.

### Solución

Refactor de `services/logging_service.py`:

| Cambio | Detalle |
|--------|---------|
| Sin IDs en pantalla | Solo `@mención`, nunca el número de Discord |
| Campos semánticos | **Por** = quien ejecutó la acción; **Miembro** = afectado |
| Bot en acciones automáticas | Campo **Origen: Automático** (sin mostrar el bot como "Usuario") |
| Títulos unificados | Formato `Módulo · Acción` (ej. `Música · Reproducción iniciada`) |
| Enlaces de música | `[YouTube](url)` en vez de URL cruda en campo "URL" |

### Ejemplos antes → después

**Inactividad (auto-reparación)**

```
Antes: Rol de Inactividad Removido (auto-reparación)
       Usuario: @user (263432021538373632)

Ahora: Inactividad · Reparación automática
       Miembro: @user
```

**Música**

```
Antes: Música: Iniciando Reproducción
       Usuario: @Alex (553300548271472666)

Ahora: Música · Reproducción iniciada
       Por: @Alex
       Enlace: [YouTube](...)
```

**Prestigio**

```
Antes: Configuración de Prestigio: Desactivado
       Usuario: @Alex (553300548271472666)

Ahora: Prestigio · Sistema desactivado
       Por: @Alex
```

### Archivos modificados

| Archivo | Cambio |
|---------|--------|
| `services/logging_service.py` | Motor central: `format_user()`, `actor`/`subject`, sin IDs |
| `cogs/roles.py` | Títulos y campos de inactividad |
| `cogs/music.py` | Títulos de música y enlaces |
| `cogs/prestige.py` | Títulos de prestigio; ranking sin "Usuario ID …" |
| `services/prestige_service.py` | Logs de puntos y baneo |
| `services/autorole_service.py` | Log de auto-rol |
| `cogs/admin.py`, `cogs/welcome.py` | Logs de configuración |
| `cogs/moderation.py` | Kick/ban/AutoMod sin IDs |
| `cogs/eve_online/zkill.py` | IDs EVE en campo separado (son datos de juego, no de Discord) |

### Convención de títulos para logs futuros

```
<Módulo> · <Acción corta>
```

Ejemplos: `Bienvenida · Sistema activado`, `AutoMod · Configuración actualizada`, `zKill · Corporación añadida`.

Al llamar `log_action`:

- `actor=interaction.user` → quien ejecutó el comando
- `subject=member` → miembro afectado por la acción
- No pasar `member=` posicional si puedes usar `actor`/`subject` explícitos

---

## 2026-07-11 a 2026-07-13 — Módulo de música: fix YouTube 403 (contexto)

### Problema original

`/play` fallaba en Oracle Cloud con:

- `Sign in to confirm you're not a bot`
- `HTTP error 403 Forbidden` al streamear URL de googlevideo.com con FFmpeg

### Causas (capas superpuestas)

1. **IP de datacenter** — YouTube bloquea más agresivo que IPs residenciales
2. **Cookies inválidas/rotadas** — YouTube renueva tokens de sesión
3. **Falta de runtime JS (deno)** — yt-dlp necesita resolver challenges de YouTube
4. **Falta de `remote_components: ejs:github`** — script solucionador de JS
5. **Streaming directo a FFmpeg** — URLs firmadas atadas a la sesión de yt-dlp

### Solución aplicada (estado actual en producción)

| Componente | Configuración |
|------------|---------------|
| Cookies | `/home/ubuntu/luna-bot/eve-bot/proyecto-luna/cookies.txt` |
| Deno | `/home/ubuntu/.deno/bin/deno` |
| yt-dlp | `remote_components: ["ejs:github"]`, `js_runtimes: {"deno": {"path": "..."}}` |
| Reproducción | **Descarga completa a disco** (`/tmp/lunabot_music/`) → FFmpeg reproduce archivo local |

**Trade-off:** la música es **confiable** pero **más lenta** al iniciar, porque `/play` espera a que termine la descarga entera antes de sonar.

### Mantenimiento periódico

- Renovar `cookies.txt` cuando vuelva el error de bot (exportar → subir de inmediato → no navegar YouTube con esa cuenta)
- Revisar `/tmp/lunabot_music/` si el disco se llena (los archivos se borran tras reproducir, pero un crash puede dejar restos)
- Mantener `yt-dlp` actualizado en el venv

---

## Guía — Cómo mejorar el tiempo de respuesta de `/play` (sin implementar aún)

Documento de referencia para futuras mejoras. **No está implementado en el código actual.**

### Por qué tarda hoy

Flujo actual cuando alguien usa `/play`:

```
1. defer()                    ← Discord muestra "pensando…"
2. Conectar al canal de voz   ← 1–5 s si el bot no estaba conectado
3. yt-dlp: resolver JS        ← 1–3 s (más la 1ª vez; luego cacheado)
4. yt-dlp: buscar en YouTube  ← 1–2 s extra si escribiste nombre, no URL
5. yt-dlp: DESCARGAR TODO     ← 5–30+ s según duración y calidad del audio
6. "Añadido a la cola"        ← recién aquí responde el bot
7. FFmpeg reproduce archivo   ← casi instantáneo (ya está en disco)
```

El cuello de botella principal es el **paso 5**: descargar el archivo **completo** antes de empezar a sonar. Eso es el precio de evitar el 403.

### Estrategias por impacto (de más fácil a más compleja)

#### Nivel 1 — Mejoras de configuración (bajo esfuerzo)

| Idea | Qué hace | Ganancia estimada |
|------|----------|-------------------|
| **Formato de audio más liviano** | Usar `worstaudio` o límite de bitrate en vez de `bestaudio/best` | Descarga 2–5× más rápida; calidad un poco menor |
| **Cookies siempre frescas** | Evitar reintentos y fallos por sesión inválida | Menos timeouts de 10–30 s |
| **yt-dlp actualizado** | `pip install -U yt-dlp` en el venv | Mejor compatibilidad con YouTube |
| **Pegar URL directa** | Educar a usuarios: URL en vez de búsqueda por nombre | Ahorra 1–2 s de búsqueda |

#### Nivel 2 — Mejoras de UX (percepción de velocidad)

| Idea | Qué hace |
|------|----------|
| **Responder antes de terminar la descarga** | Tras identificar el título (solo metadata), enviar "🔍 Descargando: **Título**…" y seguir descargando en segundo plano |
| **`/join` previo** | Usuario conecta el bot al canal antes de `/play`; la conexión de voz no suma al tiempo de espera |
| **Mensaje de progreso** | Editar el mensaje efímero mientras descarga ("Descargando… 40%") |

La percepción mejora aunque el audio tarde lo mismo en sonar.

#### Nivel 3 — Pipeline de descarga (medio esfuerzo, buen impacto real)

| Idea | Qué hace |
|------|----------|
| **Precarga de la siguiente canción** | Mientras suena la canción actual, descargar la siguiente de la cola en paralelo → `/skip` o siguiente track casi instantáneo |
| **Caché por video ID** | Si alguien pide la misma URL en 24 h, reutilizar archivo en disco sin volver a YouTube |
| **Descarga en dos fases** | Fase A: `extract_info` (rápido, solo metadata) → confirmar al usuario; Fase B: `download` en background |

#### Nivel 4 — Arquitectura avanzada (alto esfuerzo)

| Idea | Pros | Contras |
|------|------|---------|
| **Lavalink** | Estándar de bots de música; nodo dedicado; cola y precarga integradas | Servidor extra, más infraestructura |
| **Streaming híbrido** | Intentar stream; si 403, fallback a descarga | Más código, dos caminos a mantener |
| **Pool de workers yt-dlp** | Varias descargas simultáneas sin bloquear el bot | Más RAM/CPU en Oracle |

### Recomendación práctica (orden sugerido)

Si en el futuro se quiere implementar, este orden da mejor relación esfuerzo/resultado:

1. **Formato de audio más liviano** — cambio mínimo en `YTDL_OPTIONS`
2. **Respuesta temprana con título** — el usuario ve feedback en 2–3 s
3. **Precarga de la siguiente en cola** — mejora mucho la experiencia de playlist
4. **Caché por URL/video ID** — evita re-descargas repetidas
5. **Evaluar Lavalink** — solo si el módulo de música crece mucho

### Lo que NO conviene volver a intentar (ya probado)

| Enfoque | Por qué falló |
|---------|---------------|
| Stream URL directa a FFmpeg | 403 — YouTube ata la URL a la sesión de yt-dlp |
| Solo headers HTTP a FFmpeg | Mismo 403 |
| `player_client=android` sin cookies | "Sign in to confirm you're not a bot" en IP de datacenter |
| Cookies viejas | Rotadas por YouTube; hay que re-exportar |

### Comandos útiles para diagnosticar lentitud en el servidor

```bash
# Medir solo extracción de metadata (sin descargar)
time yt-dlp --cookies cookies.txt --remote-components ejs:github \
  --js-runtimes deno:/home/ubuntu/.deno/bin/deno \
  --skip-download "URL_DE_YOUTUBE"

# Medir descarga completa de audio liviano
time yt-dlp --cookies cookies.txt --remote-components ejs:github \
  --js-runtimes deno:/home/ubuntu/.deno/bin/deno \
  -f worstaudio --no-playlist "URL_DE_YOUTUBE"
```

Comparar tiempos entre `bestaudio` y `worstaudio` da una idea real de cuánto se ganaría con formato más liviano.

---

*Última actualización: 13 de julio de 2026 — logs mejorados + guía de latencia de música documentada.*


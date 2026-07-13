# Bitácora de cambios — Luna Bot

Registro detallado de cada modificación al código, con contexto, motivo y pasos de verificación.
Complementa a `vitacora-de-versiones.md` (resumen por versión).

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

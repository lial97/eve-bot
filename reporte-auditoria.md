# Reporte de Auditoría — Luna Bot (proyecto-luna)

Auditoría realizada sobre el código fuente completo (`cogs/`, `services/`, `repositories/`,
`utils/`, `database.py`, `main.py`, `config.py`) y los documentos de planificación del
repositorio. Todo lo indicado como "confirmado" fue verificado leyendo el código real, no
solo los comentarios o el historial de cambios.

## 1. Resumen ejecutivo

| Módulo | Estado en `modules.json` | Estado funcional |
|---|---|---|
| admin | activo | Funcional. Bug de sync duplicado (ver §2) |
| welcome | activo | Funcional |
| moderation | activo | Funcional, con hueco de permisos (ver §3) |
| roles | activo | Funcional |
| prestige | activo | Funcional |
| timestamps | activo | Funcional |
| music | activo | Funcional (bug de interacción ya resuelto) |
| autorole | activo | Funcional |
| zkill | **deshabilitado** | Implementado y correcto, apagado en config |
| prices | **deshabilitado** | No auditado a fondo (bajo uso, ver §6) |
| events_eve | **deshabilitado** | No auditado a fondo (bajo uso, ver §6) |
| fit_advisor | **deshabilitado** | Depende de `ANTHROPIC_API_KEY` |

## 2. Bug: comandos duplicados en el selector "/"

**Causa raíz confirmada.** `cogs/admin.py` define `/sync` con un parámetro opcional
`guild_id`:

```python
if guild_id:
    self.bot.tree.copy_global_to(guild=guild)
    synced = await self.bot.tree.sync(guild=guild)
else:
    synced = await self.bot.tree.sync()
```

`copy_global_to` + `sync(guild=...)` crea una copia de comandos **local a ese servidor**,
separada de la copia global. Como `main.py` sincroniza globalmente en cada arranque, un
servidor donde se haya ejecutado `/sync current` (o `/sync <id>`) alguna vez termina con
**dos objetos de comando por cada nombre**: el global (vivo, se actualiza solo) y el local
(congelado en el momento en que se copió). Discord los muestra como entradas separadas en
el buscador aunque el nombre y la descripción sean idénticos — exactamente lo que se ve en
las capturas con `/ayuda` y `/play`.

**Solución (una vez, en cada servidor afectado):**

```python
guild = discord.Object(id=ID_DEL_SERVIDOR)
bot.tree.clear_commands(guild=guild)
await bot.tree.sync(guild=guild)
```

Después reinicia el bot. Considera limitar quién puede usar `/sync` con `guild_id` (o
quitar esa opción salvo en tu servidor de pruebas) para que esto no vuelva a pasar.

## 3. Bug de seguridad: permisos no reforzados en comandos destructivos

`@app_commands.default_permissions(...)` **solo define el valor por defecto en la UI de
Discord**. Un administrador del servidor puede cambiarlo desde
`Ajustes del servidor → Integraciones` sin tocar el código. La única protección real
*en el código* es `@app_commands.checks.has_permissions(...)`.

Confirmado por grep en `cogs/moderation.py`:

- **Con `checks.has_permissions` (protegidos en código):** `/verify`, `/unverify`
- **Solo con `default_permissions` (sin protección en código):** `/kick`, `/ban`,
  `/softban`, `/unban`, `/timeout`, `/purge`, `/slowmode`, `/warn`, `/warns`, `/addscam`,
  `/addpermitido`, `/verificarmensaje`

**Recomendación:** añadir `@app_commands.checks.has_permissions(...)` con el permiso
correspondiente a cada uno de esos comandos. El manejador global de errores en `main.py`
(`on_app_command_error`) ya sabe responder "No tienes permisos suficientes" cuando salta
`MissingPermissions`, así que el cambio es mínimo — solo falta agregar el decorador.

## 4. Bug real: AutoMod puede borrar enlaces legítimos (incluido YouTube)

`services/automod_service.py`, dentro de `analyze_message`:

```python
db_whitelist = get_automod_list(guild_id, "whitelist")
whitelist = db_whitelist if db_whitelist else DEFAULT_WHITELIST
```

`DEFAULT_WHITELIST` incluye `youtube.com`, `youtu.be`, `zkillboard.com`, `eveonline.com`.
El problema: en cuanto el servidor tenga **una sola** entrada guardada en su whitelist
personalizada (por ejemplo, un admin usó `/addpermitido` o `/config automod_setup` una
vez), `db_whitelist` deja de estar vacío y **reemplaza por completo** la lista por
defecto — youtube.com deja de estar protegido silenciosamente. Esto coincide con el reporte
de que se borran hasta enlaces de YouTube.

**Fix de una línea:**

```python
whitelist = set(DEFAULT_WHITELIST) | set(db_whitelist or [])
```

Esto hace que la whitelist personalizada **sume** a los dominios por defecto en vez de
sustituirlos. Aplica el mismo patrón donde se lea `db_blacklist`, si corresponde revisar
listas negras personalizadas.

## 5. Corrección a una nota anterior del proyecto

Un registro anterior en `errores-bot.txt` afirmaba que "en julio 2026 se migró de RedisQ a
Websocket debido al cierre del servicio antiguo". **Esto no es exacto**: RedisQ de
zKillboard sigue activo (solo cambió de dominio a `zkillredisq.stream`). El websocket
(`wss://zkillboard.com/websocket/`) es una alternativa que existe desde hace años, no un
reemplazo forzado. El código en sí está bien implementado (protocolo de suscripción
correcto), pero la justificación escrita en la documentación era incorrecta y ya fue
corregida en `errores-bot.txt` y `arquitectura.md`.

## 6. Módulos que no se auditaron a fondo (fuera del alcance de esta pasada)

Por estar deshabilitados y no reportados como problemáticos, no se revisó línea a línea
`prices.py` ni `events_eve.py`. Si planeas activarlos, vale la pena una segunda pasada
antes de ponerlos en producción.

## 7. Confirmaciones puntuales pedidas en el historial de bugs

- `/inactividad`: SÍ hace algo. Ejecuta manualmente la misma revisión que corre sola cada
  24 horas (`cogs/roles.py`), útil para forzar el chequeo sin esperar al ciclo automático.
- `/timeout`: tiene chequeos de jerarquía de roles (no puedes mutear a alguien con rol
  igual o superior al tuyo, ni el bot puede mutear a alguien con rol superior al suyo) y
  verifica que el bot tenga el permiso `moderate_members`. Le falta el refuerzo de
  permisos del punto 3.
- `/softban`: expulsa y desbanea de inmediato para limpiar mensajes recientes — no aplica
  un baneo permanente. Es el comportamiento esperado de un softban.

## 8. Próximos pasos sugeridos (en orden de impacto)

1. Limpiar los comandos duplicados en cada servidor afectado (§2) — impacto inmediato en UX.
2. Arreglar la whitelist de AutoMod (§4) — está borrando contenido legítimo ahora mismo.
3. Reforzar permisos en comandos destructivos (§3) — riesgo de seguridad silencioso.
4. Decidir si activar `zkill`, `prices`, `events_eve`, `fit_advisor` — están listos en
   código, solo apagados en `modules.json`.

# Bitácora de cambios — Luna Bot

Registro detallado de cada modificación al código, con contexto, motivo y pasos de verificación.
Complementa a `bitacora-de-versiones.md` (resumen por versión).

Índice de documentación: [`../README.md`](../README.md).

---

## 2026-08-13 — Fix: el bot no reproducía música (yt-dlp devolvía 403)

### Motivo

El usuario reportó que el bot dejó de reproducir música: al pedir una
canción respondía como si la URL fuera inválida.

### Diagnóstico

Se entró por SSH a la VPS (Oracle Cloud, `alexanderlinares_dev@34.130.226.237`,
llave en `credential/lunabot-key`) y se revisó `journalctl -u lunabot`. Los
logs mostraban, para cada intento de reproducción:

```
ERROR: unable to download video data: HTTP Error 403: Forbidden
INFO:cogs.music:yt-dlp no pudo descargar '<url>': ...
```

Se reprodujo el error manualmente corriendo yt-dlp a mano en el servidor
(`yt-dlp -v --cookies cookies.txt -f bestaudio -o ... <url>`). La extracción
de metadata funcionaba bien, pero la descarga real del stream de audio
fallaba con 403. El log en modo verbose (`-v`) señaló la causa exacta:

> YouTube is forcing SABR streaming for this client
> [pot] PO Token Providers: none

Desde ~agosto/2026 YouTube exige un "PO Token" (proof-of-origin) para
descargar el audio real de los clientes que yt-dlp usa por defecto
(`android_vr`, `tv`, `mweb`, etc.), y el bot no tenía ningún proveedor de
PO Token configurado. yt-dlp ya estaba en su última versión (`2026.7.4`),
así que no era un problema de versión desactualizada — es la nueva
restricción de YouTube (ver
[yt-dlp#12482](https://github.com/yt-dlp/yt-dlp/issues/12482)).

Se probaron distintos `player_client` de yt-dlp (`tv`, `web_embedded`,
`web_safari`, `mweb`, `tv_simply`) contra 2 videos de prueba. Solo
`web_embedded` descargó el audio completo sin pedir PO Token; el resto
fallaba con 403 o "Requested format is not available".

### Cambios aplicados en `cogs/music.py`

- Se agregó `"extractor_args": {"youtube": {"player_client": ["web_embedded"]}}`
  a `YTDL_OPTIONS`, forzando a yt-dlp a usar el cliente `web_embedded` para
  extraer y descargar audio de YouTube, evitando así el requisito de PO
  Token que bloquea a los demás clientes.
- No se tocó `cookiefile` ni `js_runtimes` (deno) — siguen siendo necesarios
  para el challenge de JS y para que YouTube no bloquee la IP de datacenter.

### Verificación

- Se probó manualmente en el servidor: descarga exitosa de 2 canciones
  distintas con `player_client=web_embedded`.
- Se subió `music.py` corregido a la VPS (`scp`) y se reinició el servicio
  (`sudo systemctl restart lunabot`). El bot arrancó limpio, el módulo
  `music` cargó sin errores y quedó conectado como `LUNA BOT#0861`.
- Pendiente que el usuario confirme reproducción real desde Discord
  (`/play` o equivalente).

### Nota para el futuro

Este es un problema del lado de YouTube que puede volver a cambiar sin
aviso (es una carrera armamentista constante entre yt-dlp y las
protecciones anti-bot de YouTube). Si vuelve a fallar con 403 en el
futuro, repetir el diagnóstico: correr yt-dlp a mano en modo verbose
(`-v`) contra una URL que falle y revisar si pide PO Token o si cambió de
nuevo el cliente que funciona sin él. Ver también
[[project_lunabot_backup]] para la ubicación del respaldo de `.env`/`bot.db`.

---

## 2026-08-07 — Se quita el borrado de mensajes de miembros no verificados

### Motivo

El usuario reportó que el bot borraba los mensajes de miembros con el rol de
"no verificado" y que esa no era la idea: quería que los miembros no
verificados pudieran escribir con normalidad en el servidor.

### Diagnóstico

En `cogs/moderation.py`, el listener `on_message` de la cog `Moderation`
tenía un bloque ("1. Restricción de canal para usuarios no verificados") que,
cuando el servidor tenía configurados `role_not_verified` y
`verification_channel` (vía `/config`, ver `cogs/admin.py`), borraba
cualquier mensaje de un miembro con el rol de "no verificado" que escribiera
fuera del canal de verificación, y le enviaba un aviso de 10s pidiéndole
esperar a ser verificado. Era intencional en el diseño original, pero no el
comportamiento que el usuario quería.

### Cambios aplicados en `cogs/moderation.py`

- Se eliminó por completo el bloque de restricción de canal (borrado del
  mensaje + aviso) dentro de `on_message`; el listener ahora solo corre la
  AutoModeración por puntuación (spam/phishing/scam), que es un sistema
  independiente y no se tocó.
- Se eliminaron los métodos auxiliares `_has_verified_role` y
  `_has_pending_role`, que quedaron sin ningún caller tras retirar la
  restricción (los comandos `/verify` y `/unverify` gestionan los roles
  directamente con `add_roles`/`remove_roles`, no usaban estos helpers).
- Se actualizó el docstring de la clase `Moderation` para reflejar que
  `on_message` ya no restringe canales.
- No se tocaron `role_verified`, `role_not_verified`, `verification_channel`
  en `database.py`/`cogs/admin.py`: siguen existiendo como configuración de
  servidor (para `/verify`, `/unverify` y el panel de `/config`), simplemente
  ya no se usan para bloquear en qué canal puede escribir un no verificado.

### Archivos tocados

| Archivo | Cambio |
|---|---|
| `cogs/moderation.py` | Se quita el borrado/aviso a no verificados en `on_message`; se eliminan `_has_verified_role` y `_has_pending_role` (código muerto tras el cambio) |

### Verificación

- `python3 -m py_compile cogs/moderation.py` → sin errores.
- `grep -n "_has_verified_role\|_has_pending_role" cogs/moderation.py` → sin
  resultados, confirmando que no quedó código muerto colgando.
- Pendiente: reiniciar el bot en producción para que tome el cambio, y
  confirmar en vivo que un miembro con el rol de no verificado puede escribir
  en cualquier canal sin que se borre el mensaje.

---

## 2026-07-26 — Fix de `/timestamp`: asumía hora UTC en vez de la zona horaria del usuario

### Motivo

El usuario reportó que `/timestamp dia:26 mes:07 anio:2026 hora:15 minuto:00
estilo:Relativo` (pensando en 3pm hora Colombia) generó un timestamp que
Discord mostraba como "hace unas horas" en vez de "en el futuro", lo cual
consideró incorrecto porque lo usó a las 12:00 hora Colombia del mismo día.

### Diagnóstico

El cálculo aritmético del epoch era correcto en sí mismo, pero el comando
construía la fecha con `tzinfo=timezone.utc` fijo (`cogs/timestamps.py`
línea 53 original) — es decir, interpretaba `hora: 15` como 15:00 **UTC**,
no como 15:00 hora Colombia. Colombia es UTC-5, así que el epoch resultante
quedaba 5 horas antes de lo que el usuario tenía en mente:

- Epoch generado (bug): `1785078000` → 2026-07-26 15:00 UTC = 10:00 Colombia
  (ya pasado respecto al momento de invocación, ~12:00 Colombia).
- Epoch esperado: `1785096000` → 2026-07-26 20:00 UTC = 15:00 Colombia
  (correctamente en el futuro).

No había ningún parámetro ni configuración de zona horaria en el comando;
todo se asumía UTC de forma silenciosa.

### Cambios aplicados en `cogs/timestamps.py`

- Se reemplazó el `tzinfo=timezone.utc` fijo por `ZoneInfo(zona_horaria)`,
  usando el módulo estándar `zoneinfo`.
- Nuevo parámetro opcional `zona_horaria` (con `choices` para Colombia,
  México, Argentina, Chile, Perú, Venezuela, España y UTC/Hora EVE),
  por defecto `America/Bogota`.
- `pyproject.toml`: se agregó la dependencia `tzdata` para asegurar que la
  base de datos de zonas horarias esté disponible independientemente del
  sistema operativo donde se despliegue el bot (`zoneinfo` depende de datos
  del SO si no se incluye este paquete).

### Archivos tocados

| Archivo | Cambio |
|---|---|
| `cogs/timestamps.py` | Interpretación de fecha/hora según `zona_horaria` elegida (default Colombia) en vez de UTC fijo |
| `pyproject.toml` | Dependencia `tzdata` agregada |

### Verificación

- `python3 -m py_compile cogs/timestamps.py` → sin errores.
- Cálculo manual reproduciendo el caso reportado: con `zona_horaria`
  por defecto (`America/Bogota`), `dia 26 mes 07 anio 2026 hora 15 minuto 00`
  ahora da epoch `1785096000` (20:00 UTC = 15:00 Colombia), en vez del
  `1785078000` erróneo de antes.
- No hay test automatizado para este cog (requiere simular una interacción
  de Discord); `pytest` no está instalado en este entorno (falta el grupo
  de dependencias `dev` del `pyproject.toml`), así que no se corrió la
  suite completa.

### Estado

Corregido. Pendiente: desplegar y que el usuario confirme en producción que
`/timestamp` con Colombia por defecto da la hora esperada.

---

## 2026-07-23 (décima) — Incidente en producción: `/fit` entraba en loop infinito contra la API de EVE Workbench

### Motivo

El usuario reinició `lunabot` en Oracle tras el despliegue de la entrada
anterior (novena) y, mirando `journalctl -u lunabot -f` en vivo, vio que
segundos después de arrancar, `Fit.refresh_fit_index_loop` lanzaba
`TimeoutError` una y otra vez: `"Handling exception in internal background
task Fit.refresh_fit_index_loop. Retrying in 1.54s"`, repitiéndose cada
~20-40s sin parar.

### Diagnóstico

`discord.ext.tasks` reintenta la tarea **completa** desde el principio ante
cualquier excepción no atrapada — así que cada reintento volvía a arrancar
`refresh_fit_index()` desde la página 1 de `/v1/fits/public`, y volvía a
fallar en el mismo punto. Efecto neto: un loop infinito golpeando la API
pública de EVE Workbench sin parar, sin ninguna chance de completar el
índice.

Se reprodujo el problema EN VIVO con `curl` (no solo leyendo el traceback):
pedir páginas seguidas de `/v1/fits/public` con menos de ~2s de separación
hace que el servidor deje de responder por completo (0 bytes recibidos, ni
siquiera un 429) hasta que el cliente cae en timeout — confirmado con
`curl -v --max-time 8`, que mostró la conexión TLS/HTTP2 abierta pero
ninguna respuesta en 8 segundos. Con ~2-4s de separación entre requests,
en cambio, todas respondieron bien (aunque tardando 4-6s cada una — la API
es lenta de por sí, no solo estaba bloqueando).

La causa de fondo: la página 1 suele responder casi al instante (parece
cacheada del lado del servidor, coincide con el `Cache-Control: max-age=600`
que documenta el swagger), así que con la pausa original de 0.25s la
página 2 salía casi pegada a la 1 — justo el patrón que dispara el bloqueo,
siempre en el mismo punto de cada reintento.

### Cambios aplicados en `utils/eveworkbench_api.py`

- `_fetch_page` ahora atrapa `asyncio.TimeoutError`/`aiohttp.ClientError` y
  devuelve `None` en vez de dejar escapar la excepción — esto es lo que
  tumbaba `discord.ext.tasks` y disparaba su reintento agresivo de la tarea
  completa. Mismo tratamiento para `fetch_fit_eft` (corre en el callback del
  `discord.ui.Select`; sin esto, una excepción de red ahí dejaba la
  interacción de Discord colgada).
- Nueva `_fetch_page_with_retry`: reintenta una página con backoff (2s/5s/10s)
  antes de darla por perdida.
- `refresh_fit_index`: pausa mínima explícita subida de 0.25s a 1.5s entre
  páginas. Tolerancia por capas: si falla la página 1 tras reintentos,
  aborta y conserva el índice viejo (sin ella no se sabe cuántas páginas
  hay en total); si fallan páginas sueltas más adelante tras reintentos,
  las salta y sigue (se pierden esos ~100 fits puntuales, el resto del
  índice sigue sirviendo); si fallan `MAX_CONSECUTIVE_PAGE_FAILURES` (5)
  seguidas, aborta el crawl completo y conserva el índice viejo — a esa
  altura algo sistémico está mal y seguir insistiendo no suma nada.
- Nuevo `MAX_PAGES` (1000) como freno de seguridad ante un crecimiento
  inesperado del catálogo.
- Estimado de tiempo de refresh corregido: no son "1-2 minutos" como decía
  la entrada anterior, sino ~30-40 minutos reales (cada página tarda 4-6s
  en responder más la pausa de 1.5s, sobre ~380 páginas). Se actualizó el
  mensaje de `/fit` que avisa que el índice todavía se está construyendo
  (`cogs/eve_online/fit.py`).

### Verificación

- `python3 -m py_compile` sobre ambos archivos: sin errores.
- Repro manual con `curl` del comportamiento de bloqueo (arriba) antes de
  escribir el fix, para confirmar la causa real y no adivinar.
- Pendiente: no se pudo probar el fix en vivo contra producción todavía.

### Estado — bloqueado en el push

Este entorno de trabajo (`lila97@...`) **no tiene credenciales de git
configuradas**: tanto `git fetch` como `git push --dry-run` contra
`github.com/lial97/eve-bot` fallan con `"could not read Username for
'https://github.com'"`. El commit anterior (`3cd45e9`, entrada novena) sí
llegó a `origin/server-oracle` — pero por otra vía (el usuario debe tener
push configurado en otro entorno), no desde acá.

El fix de esta entrada quedó commiteado localmente (`89e0d0e`) pero **no
subido a GitHub**. Falta: subirlo desde donde se subió el commit anterior,
y luego en Oracle `git pull && sudo systemctl restart lunabot`, igual que
la vez pasada. Mientras tanto el bot en producción sigue con el código
viejo — el loop de reintentos no es una crisis de recursos (falla rápido,
no se queda colgado consumiendo nada), pero sigue golpeando la API de EVE
Workbench cada ~20-40s hasta que se aplique el fix.

### Actualización — el usuario apagó el bot, push/pull queda de su lado

El usuario confirmó que se encarga de subir el commit y reiniciar el bot
él mismo (tiene credenciales de git en otro entorno); mientras tanto apagó
`lunabot` para no seguir golpeando la API de EVE Workbench. Quedan
commiteados localmente `89e0d0e` (el fix) y `b860c0b` (esta bitácora),
2 commits por delante de `origin/server-oracle`.

---

## 2026-07-23 (decimotercera) — `/zkill sistema` pasa a ser suscripción en vivo + identidad en el título de todos los avisos

### Motivo

El usuario probó `/zkill sistema` (el reporte histórico bajo demanda,
fuente de las dos entradas anteriores) y pidió dos cambios:

1. Que funcione **igual que el resto del grupo `/zkill`** (corporación,
   alianza, personaje): una suscripción — se añade el sistema a la
   watchlist una vez, y a partir de ahí se genera un aviso automático cada
   vez que ocurre una kill ahí. No un comando que hay que volver a ejecutar
   cada vez para pedir "qué pasó últimamente".
2. Que los avisos de zKill (todos, no solo los de sistema) sean más fáciles
   de identificar de un vistazo: la corp/alianza/personaje involucrado ya
   se mostraba, pero como field a mitad del embed — pidió que esa
   identidad esté en el **título**.

### Cambio 1 — `/zkill sistema` ahora es una suscripción

Se reemplazó el comando entero: en vez de resolver el sistema y golpear la
API clásica de zKillboard bajo demanda (el código que causó los dos
incidentes de las entradas décima/duodécima — timeouts en cascada y
embeds sobre el límite de 1024 caracteres), ahora sigue exactamente el
mismo patrón que `add_corp`/`add_alliance`/`add_char`: resuelve el nombre a
`system_id` vía ESI (reutiliza `resolve_system_id`, ya existía) y lo guarda
en la watchlist con `entity_type="system"` — sin migración de base de
datos, la columna ya era un `String(20)` libre.

El matching en vivo ocurre en `process_killmail` (el método que ya procesa
CADA killmail del stream de R2Z2 contra la watchlist para
personaje/corporación/alianza): se agregó una rama para `entity_type ==
"system"` que compara contra `killmail["solar_system_id"]`. Como un
sistema vigilado no es ni "pérdida" ni "kill" de ninguna entidad propia —es
solo "pasó algo en un lugar que me importa"— se introdujo un tercer estado
(`kind = "system"`) que:
- no depende de los toggles `zkill_show_kills`/`zkill_show_losses` (esos
  solo tienen sentido para personaje/corp/alianza): un sistema vigilado
  siempre se avisa, sujeto solo al filtro de valor mínimo.
- se distingue visualmente con su propio color/ícono (dorado, ⚔️
  "Actividad") en vez de forzarlo a verde "Kill" o rojo "Pérdida", que
  serían engañosos ahí.

`/zkill list` ahora también muestra los sistemas vigilados. `/zkill
remove` no necesitó cambios (ya buscaba por `entity_id` sin importar el
tipo).

Se eliminó todo el código del reporte bajo demanda que ya no se usa:
`fetch_system_kills` y `fetch_killmail_esi` (`utils/eve_api.py`), y la
constante `ZKB_API_BASE` — `resolve_system_id` se mantiene porque el nuevo
comando de suscripción también necesita resolver el nombre a `system_id`.

### Cambio 2 — identidad + sistema en el título de todos los avisos de zKill

En `send_kill_embed` (compartido por TODAS las notificaciones de zKill:
personaje, corporación, alianza y ahora sistema), el título pasó de un
genérico "💀 Pérdida Detectada" / "🚀 Nueva Kill" a incluir la identidad de
la víctima y el sistema directamente:

```
{💀 Pérdida | 🚀 Kill | ⚔️ Actividad} — {alianza|corporación|piloto} ({nave}) en {sistema}
```

Se prioriza alianza > corporación > piloto (el nivel más agregado y rápido
de reconocer en un canal con varios avisos seguidos) — esos mismos datos
ya estaban disponibles como fields, no hizo falta ninguna llamada nueva a
ESI, solo reordenar la presentación.

### Verificación

- `python3 -m py_compile` sobre `cogs/eve_online/zkill.py` y
  `utils/eve_api.py`: sin errores.
- Repaso manual de la lógica any_loss/any_kill/any_system para los casos:
  solo sistema, sistema + pérdida combinados, y kill puro — el `kind`
  resultante y el filtro de "cuándo mostrar" se comportan como se espera.
- Pendiente: no se probó en vivo contra producción todavía (hace falta
  actividad real en un sistema vigilado, o un personaje/corp en la
  watchlist, para confirmar el embed final en Discord).

### Estado

Corregido y commiteado junto con esta entrada. El usuario se encarga del
push/pull/restart en Oracle, igual que con los cambios anteriores de esta
sesión.

---

## 2026-07-23 (duodécima) — `/zkill sistema` reventaba con embeds de más de 8 kills

### Motivo

El usuario probó `/zkill sistema` y Discord devolvió un error. Log real:

```
discord.errors.HTTPException: 400 Bad Request (error code: 50035): Invalid Form Body
In embeds.0.fields.0.value: Must be 1024 or fewer in length.
```

Causa: el campo "Últimos eventos" del embed se armaba uniendo una línea por
cada killmail (link + nombre de víctima + nave + atacantes + valor + hora).
Con varios kills (el caso real: 8), el texto unido supera el límite de
Discord de 1024 caracteres por `value` de un field — no había ningún
control de longitud.

### Cambio aplicado en `cogs/eve_online/zkill.py`

En `zkill_system_report`, antes de armar el field se acumulan líneas hasta
un margen de 900 caracteres, cortando siempre por línea COMPLETA (nunca a
la mitad de una). Si sobran líneas sin entrar, se agrega una nota final
("… y N más — ver zKillboard") con link directo al sistema en
zkillboard.com, en vez de fallar el envío completo del embed.

### Verificación

- `python3 -m py_compile`: sin errores.
- Pendiente: no se probó todavía en producción contra un sistema con
  actividad real.

### Estado

Corregido y commiteado junto con esta entrada. El usuario se encarga del
push/pull/restart en Oracle, igual que con los fixes anteriores de esta
sesión.

---

## 2026-07-23 (undécima) — El fix anterior funcionó, pero descartaba el trabajo parcial al abortar

### Motivo

El usuario subió el fix de la entrada anterior y reinició `lunabot` en
Oracle. Los logs (`journalctl -u lunabot -f`) confirmaron que el problema
central quedó resuelto: **ya no hay loop infinito**. El refresh corrió,
fue saltando páginas sueltas que fallaban (8, 50, 51, 52, 53, 54) y, al
acumular `MAX_CONSECUTIVE_PAGE_FAILURES` (5) fallos seguidos en la página
54/378, se detuvo de forma controlada y logueó un error claro — exactamente
el comportamiento diseñado.

Pero se detectó un problema nuevo al revisar el código tras ver el log
completo: `refresh_fit_index()` en ese camino de aborto hacía `return 0`
**sin guardar nada** — descartando las ~50 páginas (varios miles de fits)
que sí se habían conseguido antes del corte en la página 54. Efecto
práctico: `/fit` se iba a quedar respondiendo "el índice todavía se está
construyendo" para siempre, en cada uno de los refreshes diarios, mientras
la API de EVE Workbench siga teniendo esa "zona mala" alrededor de la
página 50-54 (posiblemente un throttle más agresivo contra esta IP,
herencia del abuso involuntario del bug de la entrada anterior — no hay
forma de confirmarlo desde acá, pero es la hipótesis más simple).

### Cambio aplicado en `utils/eveworkbench_api.py`

Se extrajo `commit_index(note)` (closure interna de `refresh_fit_index`,
opera sobre los `new_index`/`seen_ids` ya acumulados en esa llamada) y se
la invoca tanto al completar el crawl entero como al abortar por el
circuit breaker — en este último caso, **solo si `seen_ids` no está
vacío**: si no se juntó nada todavía, no hay nada que guardar y ahí sí
tiene sentido conservar intacto el índice anterior. La cobertura queda
parcial (los fits más recientes, hasta donde llegó el crawl antes del
corte) en vez de completa, pero es sensiblemente mejor que cero resultados
para siempre.

### Verificación

- Simulación local sin red: se reemplazó `_fetch_page_with_retry` por una
  función falsa que hace éxito en páginas 1-5 y falla siempre de ahí en
  adelante (mismo patrón que se vio en producción), con
  `MAX_CONSECUTIVE_PAGE_FAILURES = 3` para forzar el corte rápido. Resultado:
  el crawl corta en la página 8/20 y **guarda 15 fits en 5 naves** (los de
  las páginas 1-5) en vez de 0 — confirma que la lógica de guardado parcial
  funciona.
- `python3 -m py_compile` + `ast.parse`: sin errores.
- Pendiente: no se probó todavía contra la API real en producción.

### Estado

Commit `3638444`, encima de `b860c0b`/`89e0d0e`/`3cd45e9`. El usuario se
encarga de subirlo y reiniciar el bot él mismo, igual que con el fix
anterior.

---

## 2026-07-23 (novena) — `/fit` deja de usar IA, pasa a buscar fits reales en EVE Workbench

### Motivo

El usuario descartó por completo la idea original de `/fit` (sugerencia de
fit generada con Claude vía Anthropic API): "no sirve, no la quiero, no hay
presupuesto para tokens de IA para consultar fit de eve". Pidió investigar
si [eveworkbench.com](https://eveworkbench.com/fits) tiene API pública y,
si la tiene, cómo se podría implementar una búsqueda de fits reales
publicados por jugadores en vez de una respuesta generada.

### Investigación (antes de tocar código)

- La doc "oficial" en `devblog.eveworkbench.com/docs/api/` está desactualizada
  (última edición: agosto 2022) y ya NO coincide con la API real — describe
  endpoints `/latest/fits/...` que no existen en el servicio actual.
- Se encontró el spec real y vigente en
  `https://api.eveworkbench.com/swagger/v1/swagger.json` (Swagger UI en
  `https://api.eveworkbench.com/`) y se probaron los endpoints relevantes
  EN VIVO con `curl` (no solo leyendo docs):
  - `GET /v1/fits/public?page=N` → lista paginada de fits publicados, **sin
    autenticación**. Ahora mismo: 37,735 fits en 378 páginas de 100. Solo
    pagina — NO admite filtrar por nave ni por ningún otro criterio.
  - `GET /v1/fits/{fitId}` y `GET /v1/fits/{fitId}/eft` → detalle completo y
    EFT (texto plano estándar) de un fit publicado, también **sin
    autenticación**. Probado con un fit real (Malediction, id
    `048ce1a8-5845-4755-9273-43dcbbdd3319`).
  - La API key de EVE Workbench (Basic `clientid:apikey` según la doc vieja,
    `X-API-KEY` según el spec real) solo hace falta para leer fits
    **privados** de un personaje autenticado — nada de lo anterior la
    necesita.
  - Se confirmó que el `ShipId` que usa EVE Workbench es el mismo `type_id`
    de ESI (Malediction → 11186 en ambos lados, verificado contra
    `/universe/ids/`), así que la resolución de nombre de nave puede
    reutilizar `search_item_type` de `utils/eve_api.py` sin escribir un
    resolver nuevo.
- Limitación real detectada: al no haber búsqueda por nave en la API, hacer
  el filtrado en vivo por cada `/fit` sería pedir hasta 378 páginas por
  consulta (minutos) — inviable. Se le presentaron al usuario dos caminos
  (pegar link/id puntual vs. buscador por nave con índice local) y eligió
  el buscador completo.

### Cambios aplicados

- **Nuevo** `utils/eveworkbench_api.py`: cliente de la API pública de EVE
  Workbench. `refresh_fit_index()` pagina `/v1/fits/public` completo y arma
  un índice en memoria `ship_id -> [fits]` (más recientes primero, mismo
  orden que entrega la API); si falla a mitad de camino aborta y conserva el
  índice anterior completo (mismo criterio que ya usa
  `refresh_market_item_index` para el índice de precios). `find_fits_for_ship`
  consulta ese índice. `fetch_fit_eft` trae el EFT de un fit puntual por su
  UUID. Reutiliza `get_shared_session`/`DEFAULT_HEADERS` de `utils/eve_api.py`
  en vez de abrir una sesión aparte.
- **Nuevo** `cogs/eve_online/fit.py` (reemplaza a `fit_advisor.py`, que se
  borró): cog `Fit` con `/fit <nave>`. Refresca el índice una vez al día
  (`@tasks.loop(hours=24)`, patrón idéntico al de `prices.py`). Al buscar,
  resuelve el nombre de nave a `ship_id` con `search_item_type` (ya existía,
  funciona igual para naves porque son `inventory_type` en ESI), y si hay
  matches muestra un embed con los más recientes + un `discord.ui.Select`
  (mismo patrón ya usado en `admin.py` para `ModuleToggleSelect`) para elegir
  cuál ver en detalle — al elegir uno, edita el mensaje con el EFT completo
  en un code block y link directo al fit en eveworkbench.com.
- Limpieza de todo rastro del viejo asesor de IA, ahora sin ningún uso:
  - `config.py`: se quitó `ANTHROPIC_API_KEY`.
  - `pyproject.toml`: se quitó la dependencia `anthropic>=0.25.0`.
  - `.env` (local) y `.env.example`: se quitó la variable `ANTHROPIC_API_KEY`.
  - `cogs/eve_online/__init__.py`: `FitAdvisor` → `Fit`.
  - `cogs/admin.py`: descripción del módulo `eve_online` y `COG_LABELS`
    actualizados (ya no menciona "fit advisor"/IA).
  - `utils/command_sync.py`: la lista de cogs del módulo `eve_online` tenía
    `"FitAdvisor"` hardcodeada — si no se corregía a `"Fit"`, el nuevo
    comando `/fit` habría quedado filtrado/no sincronizado para los
    servidores con ese módulo activo. Se detectó con un grep de repaso
    después del resto de cambios, no en el diseño inicial.
- `documentacion/usuario/manual-de-usuario.md`: sección "Fit Advisor" →
  "Fits (EVE Workbench)" con la nueva forma de uso; de paso se agregó
  `/zkill sistema` a la tabla de zKillboard, que había quedado sin
  documentar en la entrada anterior (octava).

### Verificación

- `python3 -m py_compile` sobre todos los archivos `.py` tocados/nuevos: sin
  errores.
- `grep` de repaso por todo `proyecto-luna` para `fit_advisor`/`FitAdvisor`/
  `ANTHROPIC`/`anthropic`: limpio salvo el hallazgo de `command_sync.py`
  arriba, ya corregido.
- Pendiente: no se corrió el bot — falta probar en vivo que el índice se
  construye bien contra la API real (aunque cada endpoint se probó suelto
  con `curl` durante la investigación) y que el `Select` de Discord
  funciona como se espera.

### Estado

Cambios de código listos, sin desplegar ni probar en vivo. Nota para la
próxima sesión: si se quiere, correr `uv lock`/`uv sync` para que
`uv.lock` refleje la baja de la dependencia `anthropic` (no se tocó el
lockfile en esta sesión).

---

## 2026-07-23 (octava) — `/lol` y `/tft` exigen región + nuevo `/zkill sistema`

### Motivo

El usuario reportó dos pendientes:

1. En `/lol` y `/tft`, `región` era un parámetro opcional (default silencioso
   a `na`/`na1`). Si el jugador consultado no juega en NA, la consulta a la
   Riot API terminaba mirando la plataforma equivocada y devolvía datos a
   medias (o vacíos) sin avisar que la región usada no era la real del
   jugador.
2. Faltaba una forma de monitorear actividad de zKillboard por **sistema**
   (no solo por entidad en la watchlist). Caso de uso concreto: un wormhole
   propio (¿entraron y mataron a alguien?) o un hub concurrido como Jita/
   Uedama (¿están gankeando ahí ahora mismo?).

### Cambios aplicados

- `cogs/lunaGG.py`: en `/lol` y `/tft`, el parámetro `region` pasó de
  `app_commands.Choice[str] = None` (con fallback a `"na"`) a
  `app_commands.Choice[str]` sin default — Discord ahora lo marca como
  obligatorio en el propio cliente, no hay forma de omitirlo. `/pubg` se
  dejó tal cual (el usuario no lo mencionó; ahí el fallback a `steam` sigue
  teniendo sentido porque la mayoría de la base de PUBG está en ese shard).
- `utils/eve_api.py`: tres funciones nuevas para soportar el reporte por
  sistema:
  - `resolve_system_id(name)`: resuelve un nombre de sistema (ej. "Jita",
    "J115405") a su `system_id` vía ESI `/universe/ids/` — mismo patrón de
    coincidencia exacta + reintento en Title Case que ya usaba
    `search_item_type` para items.
  - `fetch_system_kills(system_id, limit)`: trae las killmails recientes de
    ese sistema desde la **API clásica** de zKillboard (`zkillboard.com/api`,
    NO R2Z2 — R2Z2 solo sirve para iterar el stream global en vivo, no
    permite filtrar por sistema).
  - `fetch_killmail_esi(killmail_id, hash)`: la API clásica de zKillboard
    solo entrega `killmail_id` + resumen `zkb` (valor, hash); víctima,
    atacantes y hora hay que resolverlos aparte vía ESI
    `/killmails/{id}/{hash}/`.
- `cogs/eve_online/zkill.py`: nuevo subcomando **`/zkill sistema <sistema>`**.
  A diferencia del resto del grupo `/zkill` (config, corporación, alianza,
  add_char, list, remove), este NO requiere permisos de administrador — es
  una consulta de solo lectura bajo demanda, no toca la watchlist ni el
  canal configurado del guild. Resuelve el nombre a `system_id`, trae hasta
  10 killmails recientes de zKillboard, las enriquece en paralelo vía ESI
  (`asyncio.gather`, para no encadenar 10 requests secuenciales) y arma un
  embed con el valor total destruido y el detalle de cada pérdida (piloto,
  nave, cantidad de atacantes, valor, hora, link directo al kill).
- `documentacion/usuario/manual-de-usuario.md`: `/lol <usuario> [región]` y
  `/tft <usuario> [región]` pasaron a `<región>` (sin corchetes) para
  reflejar que ya es obligatoria.

### Adenda — `/pubg`: `region` renombrado a `plataforma`

El usuario aclaró que en PUBG la región geográfica no aplica igual que en
LoL/TFT: no hay servidores estáticos por región, un mismo jugador de PC
puede jugar partidas en NA/EU/Asia indistintamente, y todas esas partidas
caen bajo el mismo shard `steam` de la API de PUBG (esto ya estaba reflejado
en `SHARD_CHOICES` de `utils/pubg_api.py`, que sólo distingue plataforma:
steam/xbox/psn/kakao). El problema era solo de nomenclatura: el parámetro
en `cogs/lunaGG.py` se seguía llamando `region` pese a ser plataforma, lo
cual inducía a pensar que aplicaba el mismo caso que LoL/TFT.

- `cogs/lunaGG.py`: parámetro de `/pubg` renombrado de `region` a
  `plataforma` (en la firma de la función, `@app_commands.describe` y
  `@app_commands.choices`), con la descripción aclarando explícitamente que
  en PC la región geográfica no importa. Sigue siendo opcional con default
  `"steam"` — a diferencia de `/lol`/`/tft`, aquí sí tiene sentido un
  default porque no hay ambigüedad de datos "a medias" al omitirlo.
- `documentacion/usuario/manual-de-usuario.md`: `/pubg <usuario> [región]`
  → `/pubg <usuario> [plataforma]`, con la misma aclaración.

### Verificación

- `python3 -m py_compile` sobre `cogs/lunaGG.py`, `cogs/eve_online/zkill.py`
  y `utils/eve_api.py`: sin errores de sintaxis.
- Pendiente: probar en vivo contra Discord (requiere reinicio del bot) y
  contra la Riot API / zKillboard reales — no se corrió el bot en esta
  sesión.

### Estado

Cambios de código listos, sin desplegar ni probar en vivo todavía. El
usuario adelantó que vienen "un par de cambios más" en la misma sesión.

---

## 2026-07-22 (séptima) — Despliegue en Oracle de `/donate`/`/report` + `.env` de producción al día

### Motivo

Tras el push/pull de la entrada anterior (sexta), el código ya estaba en el
servidor pero `REPORT_CHANNEL_ID` no existía en el `.env` de producción (no
se sincroniza por git a propósito) y `/report` no habría funcionado ahí. El
usuario pidió entrar por SSH, configurar todo, supervisar y confirmar que
quedara perfecto — con el ID de su servidor (`555072881751490588`, que
resultó ser el mismo valor que ya tenía `OWNER_GUILD_ID`) y el ID del canal
de reportes (`1529564851926732931`).

### Diagnóstico antes de tocar nada

- `git status`/`git log -1` en el servidor: rama `server-oracle`, HEAD
  `347bbfb`, idéntico al repo local — el pull ya se había hecho bien, sin
  drift de código.
- `modules.json` del servidor: diff vacío contra el del repo — 11 módulos,
  `donate` ya no aparece, `social` activo.
- `.env`: se inspeccionó la estructura (nombres de variable y si estaban
  vacías/con valor) sin imprimir ningún valor sensible en ningún momento —
  ni el token, ni las API keys. Confirmado: faltaba `REPORT_CHANNEL_ID`,
  `BOT_USER_AGENT` y `PAYPAL_DONATE_URL`; sobraba `EVE_REGION_JITA` (sin uso
  en el código actual). `EVE_SSO_CLIENT_ID`/`EVE_SSO_CLIENT_SECRET` estaban
  vacías pero con un comentario "opcional, a futuro — verificación de
  personaje" — son placeholders a propósito, no basura, así que no se
  tocaron (corrección respecto a como se las había caracterizado antes de
  ver ese comentario).
- Logs de las últimas 24h: los 429 / "límite de 200 comandos/día" (error
  30034) del incidente de esta mañana (04:34–06:21 UTC) ya no aparecían
  desde entonces — el reinicio más reciente (antes de esta sesión) ya había
  sincronizado los 8 servidores sin problema, así que era seguro reiniciar
  de nuevo.

### Cambios aplicados en `proyecto-luna/.env` (servidor Oracle, no versionado)

Cada cambio se hizo con backup previo del `.env` completo
(`.env.bak-<timestamp>`, quedaron 3 en el servidor de esta sesión) y
verificación con `from config import ...` (venv real del servicio) antes de
reiniciar el proceso en vivo:

| Variable | Valor | Motivo |
|---|---|---|
| `REPORT_CHANNEL_ID` | `1529564851926732931` | Requerido por el nuevo `/report` |
| `BOT_USER_AGENT` | `LunaBot/1.0 (Discord bot; contacto: lunabot.developers@gmail.com)` | Contacto real para zKillboard/ESI (antes usaba el genérico por defecto) |
| `PAYPAL_DONATE_URL` | `https://www.paypal.me/lial97` | Antes `/donate` mostraba el placeholder `paypal.me/TU_LINK_AQUI` en producción |

`EVE_REGION_JITA` se dejó tal cual — se le preguntó explícitamente al
usuario si borrarla (al no usarla ningún código) y decidió mantenerla.

### Verificación

- Dos reinicios de `lunabot.service` durante la sesión (uno tras
  `REPORT_CHANNEL_ID`, otro tras `BOT_USER_AGENT`/`PAYPAL_DONATE_URL`).
  Ambos con arranque limpio: los 11 módulos cargados, `Bot conectado como
  LUNA BOT#0861`, `Comandos globales eliminados de Discord: 0`, `Comandos
  filtrados por módulo sincronizados en 8 servidores`, cero errores o
  warnings en los logs desde cada reinicio.
- `systemctl is-active` → `active`, `is-enabled` → `enabled`.
- Un intento de verificar `/donate`/`/report` directo contra la API REST de
  Discord (`GET .../applications/{id}/guilds/{guild}/commands`) falló con
  403 en el endpoint `/applications/@me` — se abandonó esa vía en vez de
  insistir contra la app en producción, apoyándose en cambio en los logs de
  sync (ya concluyentes) y en la verificación local previa (commit sexta)
  de que `bot.tree.get_commands()` registra `donate`/`report` sin colisión.
  Pendiente que el usuario confirme `/donate` y `/report` directo en
  Discord como último paso.

### Estado

Desplegado y verificado en Oracle. Sin cambios de código en esta entrada
(solo configuración de `.env` en el servidor) — no requiere commit en el
repo, salvo esta nota de bitácora.

---

## 2026-07-22 (sexta) — `/donate` deja de ser módulo + nuevo comando `/report`

### Motivo

`/donate` era su propio módulo (`cogs/donate.py`, entrada `donate` en
`modules.json`), así que cualquier admin de servidor podía apagarlo con
`/togglemodulo donate`. Decisión del dueño del bot: no tiene sentido un
módulo entero para un comando informativo, y quiere que esté siempre
disponible. De paso se pidió un comando para que cualquier usuario pueda
reportarle un problema directo, sin pasar por los admins del servidor donde
ocurrió.

### Cambio

- `cogs/donate.py` eliminado. `/donate` se movió tal cual (mismo embed) a
  `cogs/admin.py`, dentro del cog `Admin` — que no tiene `interaction_check`
  ni gating por módulo en ningún comando, así que queda fuera del sistema de
  módulos por completo, igual que `/ayuda` o `/estado`.
- `"donate"` eliminado de `modules.json`, `MODULE_EXTENSIONS` (`config.py`) y
  `MODULE_COG_NAMES` (`utils/command_sync.py`).
- Nuevo comando `/report <mensaje>` en `cogs/admin.py`: público (cualquier
  miembro, cualquier servidor), cooldown manual de 60s por usuario (dict en
  memoria, mismo estilo que `USER_HISTORY` de `automod_service.py`), reenvía
  el mensaje como embed (autor, servidor, canal de origen) al canal fijo
  `REPORT_CHANNEL_ID` (nueva variable en `.env`, mismo patrón de parseo que
  `OWNER_GUILD_ID`). Sin esa variable configurada, responde con un error
  claro al usuario en vez de fallar en silencio.

### Verificación

- `py_compile` + import de `config`, `database`, `utils.command_sync`,
  `cogs.admin` sin errores.
- Se cargó `cogs.admin` en una instancia real de `commands.Bot` (sin
  conectar a Discord) y se confirmó `donate`/`report` en `bot.tree.get_commands()`
  sin colisión de nombres con comandos existentes.
- `uv run pytest tests/` sigue en verde (no se tocó lo que cubren esos tests).
- Grep de `cogs.donate`/`"Donate"` en todo el repo: sin referencias
  huérfanas fuera de este historial.

### Estado

Implementado en working tree de `server-oracle`, pendiente de
commit/push/pull/reinicio en Oracle. Falta rellenar `REPORT_CHANNEL_ID` en
el `.env` de producción para que `/report` funcione ahí (no tiene valor por
defecto).

---

## 2026-07-22 (quinta) — Resueltos los 33 hallazgos de severidad media/baja de la auditoría (100% cerrada)

### Motivo

Última tanda de la auditoría completa iniciada en la entrada "(octava)" del
21 de julio: los 9 hallazgos de severidad alta ya se habían resuelto (ronda
"(novena)"); esta entrada cierra los 33 restantes (23 media, 10 baja) — la
auditoría completa queda 100% resuelta. Se avanzó por las mismas 4 áreas de
la auditoría original, archivo por archivo, con verificación real (no solo
lectura de código) en cada uno: `py_compile` del proyecto completo tras cada
tanda, y pruebas funcionales dirigidas para cada bug de lógica (reproduciendo
la carrera, el bug de matching, etc. contra una DB temporal o con objetos
simulados) — no solo los fixes triviales de estilo/limpieza.

---

### 2.1 — Núcleo e infraestructura (10 hallazgos)

| Hallazgo | Fix |
|----------|-----|
| `lru_cache` cachea el objeto `GuildConfig` mutable (trampa de diseño) | `_guild_config_cache` pasó de `@lru_cache` a un `OrderedDict` manual con `session.expunge()` + docstring de advertencia explícita: nunca mutar el objeto devuelto, todo pasa por `update_guild_config`. Verificado: ningún código del repo mutaba el objeto cacheado directamente (grep). |
| `update_guild_config` invalidaba el caché de TODOS los guilds | Mismo `OrderedDict` de arriba: ahora reemplaza solo la entrada de ESE guild (`_cache_guild_config`), no vacía el resto. Probado: actualizar guild A no toca el objeto cacheado de B. |
| `add_social_subscription` sin capturar `IntegrityError` (misma carrera que `toggle_guild_module` ya resolvía) | Mismo patrón try/commit/except IntegrityError/rollback/releer. Probado: 30 intentos concurrentes de la MISMA cuenta → 0 errores, 1 sola fila. |
| `remove_social_subscription` sin escapar `%`/`_` en `ilike()` | Nuevo `_escape_like()`. Probado: buscar `"test_2"` ya no borra por accidente `"testX2"`. |
| `int()` sin manejo de error en `OWNER_ID`/`OWNER_IDS`/`OWNER_GUILD_ID`/`EVE_CORP_ID`/`NEW_ACCOUNT_DAYS`/`INACTIVITY_DAYS` | Nuevo `_parse_int_env(var_name, valor)` con mensaje claro ("La variable de entorno X debe ser un número entero..."). Probado: `OWNER_ID=no-es-un-numero` da el mensaje esperado en vez de `ValueError` críptico. |
| `DATABASE_PATH` relativa se resolvía contra el `cwd`, no `BASE_DIR` | `Path(DATABASE_PATH).resolve()` ahora solo si ya es absoluta; si es relativa, se une a `BASE_DIR` primero. Probado con `cwd=/tmp` y `DATABASE_PATH` relativa → resolvió correctamente contra `BASE_DIR`. |
| Sin validar `DISCORD_TOKEN` antes de `bot.start()` | `main()` revienta con `SystemExit` y mensaje claro si falta. Probado. |
| `[sync-debug]` a nivel `INFO` permanente (ruido en cada sync) | Bajado a `logger.debug` (6 líneas); comentario explica cómo subir el nivel para diagnosticar puntualmente. |
| `except Exception: pass` silencioso en migraciones de `init_db()` | Ahora loguea con `logger.warning`/`logger.exception` salvo el caso esperado ("duplicate column" al reintentar un `ADD COLUMN` ya aplicado). |
| Docstring de `describe_order_count` apunta a ruta vieja (`cogs/prices.py`) | Corregido a `cogs/eve_online/prices.py`. |

### 2.2 — Administración y moderación (8 hallazgos)

| Hallazgo | Fix |
|----------|-----|
| `logging_service.py`: log duplicado si `admin=True` y falta `admin_logs_channel` | Colapsados los dos `if` redundantes en uno solo que ya cubre ambos casos (`not admin` o `not sent_to_admin`). Probado: mismo escenario exacto del bug original → ahora 1 solo envío, no 2. |
| Comentario en `moderation.py` desincronizado con el bug anterior | Se resolvió solo al arreglar `logging_service.py` — el comentario ya es correcto. |
| ~110 líneas muertas en `cogs/admin.py`: `_show_config`/`_set_setting`/`_set_module` (comandos de prefijo que nunca existieron) + docstring de `Admin` que los documentaba | Eliminadas las 3 funciones y `_get_config_channel` (solo las usaba ese código muerto); docstring de `Admin` corregido a "solo slash commands". |
| `ChannelTypeSelect`/`ChannelSelect`/`ChannelSelectView` nunca instanciados, duplicaban su propio `key_map` | Eliminado el clúster completo (111 líneas). |
| `_set_setting.channel_keys`: tercera copia del mapeo tipo-canal→columna, ya le faltaba `"social"` | Resuelto al eliminar `_set_setting` (código muerto). |
| kick/ban/softban/timeout: mismo bloque de 3 checks de jerarquía copy-pasteado 4 veces | Extraído a `_check_moderation_hierarchy(interaction, member, verb, bot_permission, permission_label)`. De paso se normalizó "mutear"/"silenciar" (timeout mezclaba ambos verbos en sus propios 2 mensajes). |
| `purge`/`slowmode`: sin permiso propio del bot, sin try/except, sin límites de rango | `purge`: rango 1-500 + chequeo `manage_messages` + try/except Forbidden/HTTPException. `slowmode`: rango 0-21600 (máximo real de Discord) + chequeo `manage_channels` + try/except. |
| `welcome.py`: mensaje de bienvenida sin `allowed_mentions` (mass-ping con `@everyone` a mano) | `AllowedMentions(everyone=False, roles=False, users=True)` — `{user}` (mención del miembro nuevo) sigue funcionando. |

### 2.3 — EVE Online (8 hallazgos)

| Hallazgo | Fix |
|----------|-----|
| **Bug de lógica confirmado:** si una killmail matchea loss Y kill del mismo guild, se perdía la notificación aunque el match de kill debiera mostrarse | `any_loss and not show_losses` → reemplazado por `show_for_kill = any_kill and show_kills`, `show_for_loss = any_loss and show_losses`, `if not show_for_kill and not show_for_loss: continue`. **Reproducido el escenario exacto** (loss de "MiCorp" + kill de "Enemiga", show_losses=False, show_kills=True) con `process_killmail` real: antes se habría perdido la notificación, ahora se envía. |
| Footer/docstring de `zkill.py` seguían diciendo "Websocket" (mecanismo real: R2Z2) | Corregidos ambos. |
| `fetch_zkill_recent` (docstring falsa sobre APScheduler) y `ZKILL_WS_URL`: código muerto | Eliminados. |
| `fetch_json`/`post_json`/`fetch_market_orders`/`fetch_feed`: sesión aiohttp nueva por request | `get_shared_session()` en `utils/eve_api.py` (singleton perezoso), reutilizada también por `events_eve.py`. Probado en vivo contra ESI real: misma instancia de sesión entre `get_esi_name` y `fetch_market_orders`. |
| `events_eve.py`: `sorted()` podía mezclar fechas tz-aware (parseadas con `%z`) y naive (`datetime.utcnow()` de fallback) → `TypeError` | Todo el archivo pasó a `datetime.now(timezone.utc)` (tz-aware). Probado con una lista mixta simulando el escenario exacto: ya no revienta. |
| JSON corrupto en una secuencia R2Z2 puntual aplicaba el mismo backoff de red (hasta 300s) que un error de conexión, sin avanzar `sequence` | `except (ValueError, aiohttp.ContentTypeError)` separado alrededor de `resp.json()`: loguea distinto y avanza `sequence` igual (se pierde esa killmail puntual, el stream sigue). |
| `/precio`: fetch de buy/sell secuencial | `asyncio.gather` en vez de dos `await` seguidos. |
| `fit_advisor.py`: `except Exception: pass` sin loguear pese a que el propio comentario lo pedía | `logger.exception(...)`. |

### 2.4 — Música e integraciones externas (7 hallazgos)

| Hallazgo | Fix |
|----------|-----|
| `_start_playback`/`_play_next`: casi duplicados, ya divergidos (uno pasaba `actor=` al log, el otro no) | Unificados en `_advance_queue(interaction, log_title, actor=None)`. |
| Sin límite de cola/descargas por servidor | `MAX_QUEUE_SIZE = 25`, chequeado en `/play` antes de descargar (no después). |
| `prestige_service.add_prestige`: resolvía el mismo `member` dos veces + `except:` desnudo | `_resolve_member(guild, user_id)` compartido, `except discord.HTTPException`. Probado: `fetch_member` llamado 1 sola vez (antes 2), no 2. |
| Baneo automático fallido (`discord.Forbidden`) desaparecía en silencio | Ahora `logger.warning` + `LoggingService.log_action` reportando el fallo. Probado: el log "Baneo automático FALLÓ" se emite. |
| Redundancia confirmada entre `kick_api.py`/`twitch_api.py` (OAuth client-credentials) y `riot_api.py`/`pubg_api.py` (`_get` + traducción de status) | Nuevo `utils/api_common.py`: `ClientCredentialsToken` (Kick/Twitch) y `get_json()` (Riot/PUBG, con mensajes de error específicos por servicio vía `error_messages`). Probado: mensajes de error idénticos a los de antes, token OAuth funciona igual. |
| `_connect_voice` solo reintentaba ante `TimeoutError` | Agregado `except discord.ClientException` (conexión de voz duplicada/colgada): fuerza `disconnect(force=True)` del `VoiceClient` viejo y reintenta una vez. |
| `/prestigioup` sin tope superior | `MAX_PRESTIGIOUP_POINTS = 100.0`. |

---

### Verificación global

1. `python -m py_compile` sobre los ~36 archivos `.py` del proyecto (incluye `utils/api_common.py`, nuevo) → sin errores, repetido después de cada tanda de cambios.
2. Carga real de los 13 cogs/extensiones (11 módulos + `cogs.owner`, con `eve_online` ya habilitado globalmente) contra una instancia real de `commands.Bot`, sin conectar a Discord → sin errores, repetido varias veces durante la sesión.
3. Pruebas funcionales dirigidas (no solo lectura de código) para cada bug de lógica real:
   - Caché por-guild y invalidación selectiva (`update_guild_config`/`delete_guild_data`).
   - Carrera de `add_social_subscription` con 30 llamadas concurrentes reales.
   - Escape de comodines en `remove_social_subscription`.
   - `_parse_int_env` con valor inválido.
   - Resolución de `DATABASE_PATH` relativa contra `BASE_DIR` con `cwd` distinto.
   - Bug de matching loss/kill de zKill, reproducido con `process_killmail` real y un bot/guild simulados.
   - `sorted()` con fechas mixtas tz-aware/naive en `events_eve.py`.
   - Sesión aiohttp compartida entre `get_esi_name` y `fetch_market_orders` contra ESI real.
   - Doble resolución de member en `prestige_service.add_prestige` (conteo de llamadas a `fetch_member`) y reporte del baneo fallido.
   - Mensajes de error de `riot_api`/`pubg_api` tras el refactor a `utils/api_common.py` (incluye status no mapeado → mensaje genérico correcto).

### Archivos tocados

`database.py`, `config.py`, `main.py`, `utils/command_sync.py`, `utils/helpers.py`, `services/logging_service.py`, `cogs/moderation.py`, `cogs/admin.py`, `cogs/welcome.py`, `cogs/eve_online/zkill.py`, `utils/eve_api.py`, `cogs/eve_online/events_eve.py`, `cogs/eve_online/prices.py`, `cogs/eve_online/fit_advisor.py`, `cogs/music.py`, `services/prestige_service.py`, `cogs/prestige.py`, `utils/api_common.py` (nuevo), `utils/twitch_api.py`, `utils/kick_api.py`, `utils/riot_api.py`, `utils/pubg_api.py`, `documentacion/historial/bitacora.md`.

### Estado

Los 42 hallazgos de la auditoría completa (entrada "octava" del 21 de julio)
quedan resueltos al 100%: 9 altos (ronda "novena") + 33 medios/bajos (esta
entrada). Implementado en working tree de `server-oracle`, pendiente de
commit/push/pull/reinicio en Oracle.

---

## 2026-07-22 (cuarta) — Diagnóstico en vivo en Oracle, `eve_online` global ON, log de zkill sin mensaje

### Motivo

El usuario pidió conectarse por SSH al servidor de producción (Oracle,
`34.130.226.237`), reiniciar el bot, supervisar los logs y verificar que los
archivos del servidor coincidan con el repo — análisis completo del bot en
ejecución. Se hizo con la clave que compartió, en modo mayormente de
diagnóstico (solo lectura salvo dos cambios puntuales, ver abajo).

### Hallazgo principal: el 429 persistente NO es un rate-limit de minutos

El traceback completo (antes truncado en los logs pegados por el usuario)
reveló el error real:

```
discord.errors.HTTPException: 429 Too Many Requests (error code: 30034):
Max number of daily application command creates has been reached (200)
```

Discord limita a **200 "creaciones" de comandos por día, por aplicación
completa** (no por servidor) — un límite totalmente distinto al rate-limit
de minutos que se venía asumiendo. `journalctl` confirmó que este error
30034 apareció por primera vez a las **23:02 del 21 de julio**, antes de que
empezara ninguno de los fixes de esta semana. Cada reinicio y cada `/sync`
manual durante el incidente (antes y después del guard) sumó más intentos
de "creación" contra esa cuota, hasta agotarla del todo.

**Verificado en vivo:** tras el reinicio pedido por el usuario, 7 de los 8
servidores sincronizaron sin problema. "SERVIDOR LUNA BOT" recibió otro 429
casi de inmediato; se esperó el tiempo que Discord pidió (311.70s), y al
reintentar solo, volvió a fallar con otro 429 (431.81s) — confirma que
ningún reintento ni reinicio lo destraba: solo se resuelve esperando a que
Discord resetee la cuota diaria (no es algo que el código controle).

**Conclusión operativa:** no tocar `/sync`, `/togglemodulo` ni reiniciar el
proceso por causa de "SERVIDOR LUNA BOT" el resto del día — cualquier
intento nuevo compite por la misma cuota agotada y no ayuda. Los otros 7
servidores están sanos.

### Verificación de archivos del servidor vs repo

`git rev-parse HEAD` idéntico en el servidor y en este entorno
(`32955dc...`) — sin drift de código. Se encontraron dos diferencias reales:

1. **`proyecto-luna/modules.json` con un cambio sin commitear en el
   servidor:** `eve_online.enabled` en `false` → `true`. El usuario confirmó
   que lo cambió él mismo manualmente. Se aplicó el mismo cambio en este
   repo (ver abajo) para que quede versionado y no se pierda ni se revierta
   en el próximo deploy.
2. **`.env` sin `YTDL_COOKIEFILE`/`YTDL_DENO_PATH`** (pendiente desde el fix
   de rutas hardcodeadas de `music.py`, nunca se había aplicado en el
   servidor). Se agregaron directo en el `.env` de producción con los
   valores reales (confirmados: ambos archivos —`cookies.txt` y el binario
   de `deno`— existen en las rutas esperadas), con backup del `.env`
   original (`.env.bak-20260722003202`) antes de tocarlo.

### Cambios aplicados

**`proyecto-luna/modules.json`:** `eve_online.enabled: false → true`
(módulo EVE Online habilitado globalmente de nuevo — decisión del usuario,
tomada directo en el servidor y ahora reflejada también en el repo).

**`cogs/eve_online/zkill.py`:** el log `Error en run_killstream (R2Z2): {e}`
salía **vacío** (`Error en run_killstream (R2Z2): `, sin nada después de
los dos puntos) — algunas excepciones que caen en ese `except Exception`
genérico (típicamente `asyncio.TimeoutError`) tienen `str(e)` vacío por
diseño de Python, así que el log no daba ninguna pista de qué había
fallado. Se agregó `type(e).__name__` al mensaje:
`f"Error en run_killstream (R2Z2): {type(e).__name__}: {e}"`. Cambio
puramente de diagnóstico — no altera el comportamiento del backoff/retry,
que ya funcionaba correctamente (el loop de R2Z2 se recupera solo).

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `proyecto-luna/modules.json` | `eve_online.enabled` → `true` (llevado del servidor al repo) |
| `cogs/eve_online/zkill.py` | Log de error incluye `type(e).__name__` para no quedar vacío |
| `.env` (solo en el servidor, no versionado) | Agregado `YTDL_COOKIEFILE` y `YTDL_DENO_PATH` |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python3 -c "import json; json.load(open('modules.json'))"` → JSON válido.
2. `python -m py_compile cogs/eve_online/zkill.py` → sin errores.
3. Confirmado en el servidor: `cookies.txt` y el binario de `deno` existen
   en las rutas puestas en `.env` (`ls -la` antes de escribir el `.env`).
4. **Pendiente:** el fix de `zkill.py` requiere un restart para tomar
   efecto (Python no recarga código en caliente); no se reinició de nuevo
   en esta sesión para no generar otro intento de sync inútil contra
   "SERVIDOR LUNA BOT" — se puede desplegar en el próximo reinicio natural,
   o antes si el usuario lo pide explícitamente.

### Estado

`modules.json` y `zkill.py`: implementados en working tree de
`server-oracle`, pendiente de commit/push/pull. El `.env` del servidor ya
tiene los valores nuevos aplicados directamente (no requiere deploy). El
límite de 200 comandos/día para "SERVIDOR LUNA BOT" sigue sin resolverse —
es exclusivamente cuestión de tiempo del lado de Discord.

---

## 2026-07-22 (tercera) — Fix: `IntegrityError` real en `get_or_create_guild_config`/`update_guild_config`

### Motivo

Tras desplegar el fix anterior (timeout de 5 min + `on_guild_remove`), el
usuario reinvitó el bot a "SERVIDOR LUNA BOT" mientras el sync viejo todavía
colgaba esperando el 429 original (se ve en el log: varios "ya hay un sync
en curso... hace Ns" con N creciendo, hasta que a los 382s se libera solo).
En medio de eso, `on_message` de `cogs/roles.py` reventó con:

```
sqlalchemy.exc.IntegrityError: (sqlite3.IntegrityError) UNIQUE constraint
failed: guild_config.guild_id
```

### Causa raíz (bug preexistente, expuesto por los fixes de esta semana)

`get_or_create_guild_config` y `update_guild_config` seguían el patrón
"SELECT, si no existe INSERT" **sin capturar `IntegrityError`** — a
diferencia de `toggle_guild_module`, que ya tenía este mismo problema
resuelto correctamente desde antes. Es una carrera clásica: dos llamadas
concurrentes ven "no existe" en su SELECT casi al mismo tiempo, ambas
intentan el INSERT, y la segunda choca con la restricción `UNIQUE` sobre
`guild_id`.

**Por qué esto no se veía antes y apareció justo ahora:** antes de la
entrada "(novena)" de esta bitácora, todas las llamadas a `database.py`
corrían síncronas y serializadas en el único hilo del event loop — dos
llamadas a `get_or_create_guild_config` nunca podían ejecutarse
literalmente al mismo tiempo, así que la carrera existía en el código pero
era casi imposible de disparar en la práctica. Al migrar todo a
`asyncio.to_thread` (fix del hallazgo alta "I/O bloqueante"), estas llamadas
pasaron a correr en hilos reales del pool de ejecutores — la carrera dejó
de ser teórica. Y el nuevo `on_guild_remove` (entrada anterior) empeoró la
ventana de oportunidad: al borrar la fila de `guild_config` de un servidor
que se reincorpora, cualquier ráfaga de mensajes con varios `on_message` de
distintos cogs (`roles`, `moderation`, `prestige`, etc.) pidiendo la config
casi a la vez encuentra "no existe" en todos, y varios intentan crearla al
mismo tiempo.

En resumen: dos cambios de esta semana, cada uno correcto por separado,
combinados expusieron un bug de concurrencia que ya estaba latente en el
código desde antes.

### Fix

Mismo patrón que ya usaba `toggle_guild_module` (capturar `IntegrityError`,
hacer `rollback()`, releer la fila que sí quedó insertada), aplicado a:
- `get_or_create_guild_config`: si el `commit()` del INSERT falla por
  `IntegrityError`, se hace `rollback()` y se relee la fila ganadora. Si por
  algún motivo tampoco está ahí, se re-lanza la excepción original (no debería
  pasar nunca; sería un bug distinto).
- `update_guild_config`: mismo mecanismo, pero además hay que **reaplicar
  los `kwargs`** sobre la fila releída (la fila que se intentó crear e
  insertar se descarta entera junto con los cambios que traía).

### Verificación

1. `python -m py_compile database.py` y sobre el proyecto completo → sin errores.
2. **Reproducción directa de la carrera** (no solo revisión de código):
   30 llamadas concurrentes a `get_or_create_guild_config` para un guild
   inexistente, lanzadas con `asyncio.gather` — antes de este fix esto
   habría reventado con el mismo `IntegrityError` visto en producción con
   alta probabilidad; con el fix, **0 errores en 30 intentos** y exactamente
   **1 fila** resultante en `guild_config` (sin duplicados). Misma prueba
   repetida con `update_guild_config` (30 llamadas concurrentes sobre un
   guild nuevo): 0 errores, 1 fila.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `database.py` | `get_or_create_guild_config` y `update_guild_config` capturan `IntegrityError` en el INSERT y reintentan sobre la fila ganadora, igual que `toggle_guild_module` |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Estado

Implementado en working tree de `server-oracle`, pendiente de
commit/push/pull/reinicio en Oracle.

---

## 2026-07-22 (segunda) — Timeout de 5 min en el candado de sync + borrado de datos al expulsar el bot

### Motivo

Después de desplegar el guard de la entrada anterior, el usuario siguió
viendo el warning `ya hay un sync en curso para SERVIDOR LUNA BOT — se omite
este pedido` incluso **después de reiniciar el bot**. Esto exponía un efecto
secundario no previsto del guard: mientras el intento original (el que había
quedado esperando el backoff del 429) seguía vivo dentro de
`await bot.tree.sync(guild=guild)`, el candado bloqueaba *cualquier* otra
acción que tocara comandos para ese guild — `/togglemodulo`, `/config`,
`/sync`, todo. El servidor quedó totalmente inconfigurable hasta que ese
intento colgado terminara por su cuenta. El usuario terminó expulsando al
bot de ese servidor. Pidió dos cosas: el timeout de 5 minutos que ya se
había ofrecido en la ronda anterior, y que expulsar al bot borre toda la
configuración de ese servidor de la base — "medida de seguridad" para no
dejar datos huérfanos de servidores donde el bot ya no está.

### 1. Timeout de 5 minutos en el candado de `sync_guild_commands`

**Problema con el diseño anterior:** `_syncing_guilds` era un `set[int]` sin
noción de tiempo — un guild quedaba en el set hasta que el `finally` de la
llamada que lo puso ahí se ejecutara, sin importar cuánto tardara. Si esa
llamada quedaba genuinamente colgada (backoff de 429 anormalmente largo,
compuesto por reintentos previos a que existiera el guard), el guild
quedaba bloqueado hasta el próximo reinicio del proceso — que fue
exactamente lo que pasó.

**Fix:** `_syncing_guilds` pasó de `set[int]` a `dict[int, tuple[float,
int]]` — guarda cuándo empezó cada sync (`time.monotonic()`) y un token
único (contador `itertools.count()`). Al pedir el candado:
- Si hay uno y lleva menos de `_SYNC_LOCK_TIMEOUT_SECONDS` (300s = 5 min):
  se bloquea igual que antes.
- Si lleva más de 300s: se considera colgado, se loguea como warning
  distinto (`"...se considera colgado, se libera el candado y se
  reintenta"`) y se deja pasar el nuevo intento.

**Condición de carrera que había que evitar:** si el intento viejo (colgado)
finalmente termina *después* de que uno nuevo ya tomó el candado por
timeout, su `finally` no debe borrar el candado del nuevo — si no, un
tercer intento podría colarse mientras el segundo sigue en curso. Se
resolvió guardando el candado propio en una variable local (`my_lock`, una
tupla `(timestamp, token)`) y comparando por **identidad** (`is`) en el
`finally`: solo se borra si `_syncing_guilds.get(guild.id) is my_lock`. Como
cada intento crea su propia tupla nueva, la comparación por identidad nunca
confunde el candado de un intento con el de otro, aunque coincida en
contenido.

**Verificación (pruebas directas, sin Discord real):**
1. Candado reciente (0s) → bloquea, `sync_guild_commands` devuelve `False`.
2. Candado con timestamp de hace 301s (> 300s) → se libera solo, el sync
   corre y devuelve `True`.
3. Simulado el caso de carrera (intento viejo termina tarde, después de que
   uno nuevo ya tomó el candado) → el `finally` del viejo **no** borra el
   candado del nuevo (confirmado comparando identidad de tupla).
4. `python -m py_compile utils/command_sync.py` → sin errores.

### 2. Borrado de configuración al expulsar/salir el bot de un servidor

**Nuevo:** `database.py` gana `delete_guild_data(guild_id)`, que borra en
una sola transacción todas las filas de ese `guild_id` en las 9 tablas
por-servidor (`GuildConfig`, `GuildModule`, `Warning`, `ZkillWatchlist`,
`AutoModList`, `SocialSubscription`, `SocialSeen`, `MemberActivity`,
`Prestige` — listadas en `_GUILD_SCOPED_MODELS`, con nota en el código de
que hay que agregar ahí cualquier modelo nuevo con `guild_id`) y limpia el
caché de `get_or_create_guild_config`.

`main.py` gana el handler `on_guild_remove(guild)` (junto a `on_guild_join`,
que ya existía): llama a `delete_guild_data` vía `asyncio.to_thread` y
loguea el resultado; si falla, lo loguea con `exception` sin tumbar el bot
(mismo patrón que el resto de los event handlers de `main.py`).

**Efecto práctico, para que quede documentado:** si un servidor expulsa al
bot y luego lo reinvita, **no recupera nada** de su configuración anterior
(canales, roles, warnings, prestigio, listas de automod, etc.) — arranca
igual que un servidor nuevo, con el asistente de módulos de
`send_module_setup_wizard` incluido. Es el comportamiento pedido
explícitamente ("medida de seguridad"), pero vale tenerlo presente si en el
futuro un servidor expulsa al bot por error esperando poder reinvitarlo sin
perder nada.

**Verificación:**
1. `python -m py_compile` sobre `database.py`, `main.py` → sin errores.
2. Prueba funcional contra una DB temporal con **dos servidores** (A y B):
   se insertó una fila en cada una de las 7 tablas con datos relevantes
   (`guild_config`, `guild_modules`, `warnings`, `zkill_watchlist`,
   `automod_list`, `social_subscriptions`, `social_seen`) para ambos
   guilds, se llamó `delete_guild_data(guild_A)`, y se confirmó: **cero**
   filas restantes de A en las 9 tablas, y las de B **intactas** (mismo
   conteo antes/después) — confirma que el filtro por `guild_id` no se
   escapa a otros servidores.
3. `import main` con el venv del proyecto → carga limpio, `on_guild_remove`
   presente como atributo del módulo.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `utils/command_sync.py` | `_syncing_guilds` con timestamp + token; timeout de 5 min; liberación de candado segura ante condición de carrera |
| `database.py` | `_GUILD_SCOPED_MODELS`, `delete_guild_data(guild_id)` |
| `main.py` | `on_guild_remove` — borra datos del servidor al expulsar/salir el bot |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Estado

Implementado en working tree de `server-oracle`, pendiente de
commit/push/pull/reinicio en Oracle. El servidor "SERVIDOR LUNA BOT" ya fue
expulsado por el usuario durante el diagnóstico de este problema — si se
reinvita, con este fix desplegado debería entrar limpio (sin config previa)
y sincronizar sin arrastrar ningún candado ni rate-limit residual del
incidente anterior (el candado en memoria se limpia con cualquier reinicio;
el rate-limit de Discord del lado de su API es independiente de este
código y se resuelve solo con tiempo).

---

## 2026-07-22 — Guard contra `/sync` repetido sobre un guild con sync en curso

### Motivo

Tras desplegar el fix de la entrada "(novena)" (commit `8d1d123`) y reiniciar
el bot en Oracle, el usuario pegó los logs del arranque: los 12 cogs
cargaron bien, `on_ready` **no** se volvió a disparar (confirma que el fix
del incidente original funciona — no aparece el log "se disparó de nuevo
(reconexión)"), y 6 de los 7 servidores sincronizaron sus comandos sin
problema. El servidor "SERVIDOR LUNA BOT" sí volvió a dar 429 — pero esa era
la conclusión esperada: ese guild venía arrastrando la deuda de rate-limit
del incidente original (documentado en la entrada "(octava)"), y Discord
trackea ese castigo del lado de su API por guild, no se resetea porque el
bot reinicie o el código se corrija.

Lo que sí resultó ser un problema nuevo: en el log se veían intentos de sync
repetidos contra **ese mismo servidor en solitario** (sin pasar por los
demás guilds), separados por 40s y luego 2min, sin ningún patrón que
encajara con `on_ready` (recorre todos los guilds) ni con `/sync` sin
`guild_id` (ídem). Preguntado directamente, el usuario confirmó: estuvo
ejecutando `/sync` manualmente varias veces contra ese servidor mientras
seguía en la ventana de espera del 429 anterior. Cada intento nuevo suma
otro PUT al mismo endpoint ya castigado por Discord, lo que puede alargar la
espera en vez de acortarla — un admin impaciente reintentando sin saberlo
empeora el problema que está tratando de resolver.

### Fix: guard de "sync en curso" por guild

**`utils/command_sync.py`:** nuevo set a nivel de módulo `_syncing_guilds:
set[int]`. `sync_guild_commands(bot, guild)` ahora:
1. Si `guild.id` ya está en el set, loguea un warning y retorna `False` sin
   tocar `bot.tree` ni hacer ningún request — no encola un segundo PUT
   contra un endpoint que ya está en backoff.
2. Si no, agrega `guild.id` al set, corre la lógica de siempre dentro de un
   `try/finally`, y **siempre** lo saca del set al terminar (éxito, error
   interno, o lo que sea) — así un fallo no deja el guild bloqueado para
   sync futuros indefinidamente.
3. La firma cambió de `-> None` a `-> bool`: `True` si el sync corrió,
   `False` si se omitió por haber uno en curso. Los llamadores que no les
   importa el resultado (`on_ready`, `on_guild_join`, `/togglemodulo`,
   `ModuleToggleSelect.callback`, `/config module`) no necesitaron cambios —
   simplemente ignoran el valor de retorno, igual que antes ignoraban el
   `None` implícito.

**`cogs/admin.py`:** `/sync` (rama de un solo guild) y `/limpiarsync` ahora
revisan el `bool` devuelto por `sync_guild_commands`; si es `False`, le
avisan al usuario con un mensaje explícito en vez de reportar éxito falso:
"⏳ Ya hay un sync en curso para **{guild}**... Volver a intentarlo ahora no
lo acelera — al contrario, puede sumar otro 429 y alargar la espera."

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `utils/command_sync.py` | `_syncing_guilds` (set de guild_ids con sync en curso); `sync_guild_commands` ahora devuelve `bool` y se guarda con `try/finally` |
| `cogs/admin.py` | `/sync` y `/limpiarsync` avisan con mensaje claro si el sync se omitió por estar ya en curso |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todo el proyecto → sin errores.
2. Prueba directa del guard (sin tocar Discord real, con un `bot`/`tree`
   simulados):
   - Guild ya marcado como "syncing" → `sync_guild_commands` devuelve
     `False` de inmediato y **no** llama a ningún método de `bot.tree`
     (verificado con un objeto que revienta si se le llama cualquier
     atributo).
   - Camino feliz (nadie más sincronizando) → devuelve `True` y el guild
     queda limpio de `_syncing_guilds` al terminar.
   - Camino con excepción interna (`bot.tree.clear_commands` lanza
     `RuntimeError`) → devuelve `False` y el guild **igual** queda limpio
     de `_syncing_guilds` (confirma que el `finally` cubre también el caso
     de error, no solo el éxito).
3. **Pendiente de confirmar en producción:** que reintentar `/sync` contra
   "SERVIDOR LUNA BOT" mientras siga en su ventana de 429 actual ahora
   muestre el mensaje de aviso en vez de disparar otro PUT. Por lo demás, el
   429 de ese servidor específico solo se resuelve esperando — no hay acción
   de código que lo acelere.

### Estado

Implementado en working tree de `server-oracle`, pendiente de
commit/push/pull/reinicio en Oracle.

---

## 2026-07-21 (novena) — Resueltos los 9 hallazgos de severidad alta de la auditoría

### Motivo

Continuación directa de la entrada "(octava)": tras documentar los 42 hallazgos
de la auditoría completa, el usuario pidió resolver primero **todos** los de
severidad alta, con instrucción explícita de dejar todo detallado en esta
bitácora a medida que se avanza. Esta entrada cubre los 7 puntos de acción que
resuelven los 9 hallazgos alta (el bypass de permisos cuenta como 3 hallazgos —
`/sync`, `/limpiarsync`, `/recargar` — resueltos con el mismo mecanismo).

Alcance final: 22 archivos de `proyecto-luna/` tocados, ~720 líneas
modificadas. Todo verificado con `python -m py_compile` sobre el proyecto
completo, carga real de los 12 cogs (11 módulos + owner) sin conectar a
Discord, y pruebas funcionales en runtime contra una base de datos SQLite
temporal (incluida una prueba de escrituras concurrentes reales) y contra la
API real de ESI (ver detalle de verificación en cada punto).

---

### 1. I/O de SQLite bloqueaba el event loop completo (`database.py` — alta)

**Decisión de alcance:** el hallazgo original tenía 312 posibles puntos de
llamada según una primera medición (regex demasiado amplia, matcheaba
cualquier `get_*`/`add_*` del código, no solo funciones de `database.py`). Se
remidió con precisión antes de tocar nada: **115 llamadas reales** a las 18
funciones públicas de `database.py`, más **7 usos crudos** de `SessionLocal()`
fuera de `database.py` (en `services/prestige_service.py`, `cogs/prestige.py`,
`cogs/roles.py`). Se preguntó al usuario cómo abordarlo dado el tamaño real;
eligió la conversión completa en esta misma sesión.

**Mecanismo elegido:** todas las funciones de `database.py` siguen siendo
síncronas (SQLAlchemy no tiene una versión async sin cambiar de driver); lo
que cambia es que **todo el código que las llama ahora lo hace envuelto en
`await asyncio.to_thread(func, ...)`**, para que la consulta corra en el pool
de hilos de asyncio y no bloquee el hilo único del event loop mientras dura.

**Cómo se hizo (para que quede reproducible si hay que repetirlo en otro
archivo más adelante):**

1. Se generó la lista exacta de líneas que llaman a las 18 funciones de
   `database.py` fuera de `database.py`, con contexto completo de línea
   (no solo el nombre) para poder detectar falsos positivos a mano — se
   encontró y excluyó un caso real: un comentario en `main.py` que mencionaba
   `init_db()` como texto, no como llamada.
2. Reemplazo mecánico con un script Python (no `sed`/sustitución ciega):
   para cada línea real, `FUNC(` → `await asyncio.to_thread(FUNC, `. Esto
   funciona sin necesidad de balancear paréntesis manualmente porque
   `asyncio.to_thread(func, /, *args, **kwargs)` reenvía tanto posicionales
   como keyword args tal cual — el paréntesis de cierre original de la
   llamada sigue siendo válido para el nuevo `asyncio.to_thread(...)`.
   90 de las 94 líneas encontradas se resolvieron así automáticamente.
3. **3 excepciones detectadas con un chequeo AST** (no con el ojo): funciones
   *síncronas* en `cogs/admin.py` que llamaban a `database.py` — el reemplazo
   ciego ahí habría dejado un `await` fuera de una función `async`, que es
   `SyntaxError` en Python:
   - `Admin._module_active()` y `Admin._get_config_channel()` pasaron a ser
     `async def`; sus 7 llamadores (todos ya `async`) ganaron `await`. El
     closure local `is_active()` dentro de `config_show` también pasó a ser
     `async def` con `await` en sus 7 usos.
   - `ModuleToggleSelect._build_options()` **no podía** pasar a async: la
     llama `discord.ui.Select.__init__`, y los constructores de Python no
     pueden hacer `await`. Se resolvió con un factory async:
     `ModuleToggleView.create(bot, guild_id, timeout=...)` precalcula las
     opciones vía `asyncio.to_thread` ANTES de construir la View/Select, que
     ahora reciben `options` ya listo por parámetro en vez de calcularlo
     ellos mismos. Los 3 puntos de construcción (`main.py` en el asistente de
     bienvenida, y dos en `cogs/admin.py`) pasaron de
     `ModuleToggleView(bot, guild_id)` a `await ModuleToggleView.create(...)`.
4. **Los 7 `SessionLocal()` crudos** se resolvieron caso por caso, separando
   el I/O de DB (que va a un hilo) de las llamadas a Discord que deben seguir
   en el event loop (fetch_member, ban, LoggingService):
   - `services/prestige_service.py`: `add_prestige`/`reset_prestige` ahora
     delegan la escritura a helpers nuevos `_apply_prestige_change`/
     `_apply_prestige_reset` (síncronos, corridos vía `to_thread`); el
     baneo automático y el logging quedan fuera del hilo, en la corrutina.
     Se agregó `PrestigeService.get_points()` (lectura simple, mismo patrón
     que `reward_message`/`get_top_prestige`, ya síncronos y ahora llamados
     vía `to_thread` desde `cogs/prestige.py`).
   - `cogs/roles.py`: los dos bloques `with SessionLocal()` (registro de
     actividad por mensaje, y el mapa de actividad del guild en el chequeo de
     24h) se extrajeron a funciones de módulo `_touch_member_activity()` y
     `_get_guild_activity_map()`, llamadas con `to_thread`.
5. **`import asyncio` agregado** donde faltaba: `cogs/autorole.py`,
   `cogs/moderation.py`, `cogs/prestige.py`, `cogs/roles.py`,
   `cogs/welcome.py`, `services/autorole_service.py`,
   `services/logging_service.py`, `services/prestige_service.py`,
   `utils/checks.py`, `utils/command_sync.py`.

**Por qué también se agregó `PRAGMA journal_mode=WAL` + `busy_timeout` en
`database.py` (no estaba en el pedido de "alta", pero es necesario para que
el fix de arriba no introduzca un problema nuevo):** antes de este cambio,
todas las llamadas a la DB corrían serializadas en el único hilo del event
loop — nunca había dos queries tocando SQLite al mismo tiempo, aunque fuera
por accidente. Con `asyncio.to_thread`, eso deja de ser cierto: dos comandos
pueden golpear la DB **en paralelo de verdad** por primera vez. Sin WAL,
SQLite solo permite un escritor a la vez y falla rápido
(`database is locked`) ante el primer conflicto real. Se agregó un listener
`@event.listens_for(engine, "connect")` que aplica `PRAGMA journal_mode=WAL`
+ `PRAGMA busy_timeout=5000` (5s) a cada conexión nueva.

**Verificación (todo ejecutado, no solo revisado a ojo):**
1. `python -m py_compile` sobre los ~35 archivos `.py` del proyecto → sin
   errores (esto por sí solo habría fallado si algún `await` hubiera quedado
   en una función sin marcar `async`).
2. Carga real de los 12 cogs (`bot.load_extension(...)` para los 11 módulos
   activos en `modules.json` + `cogs.owner`) contra una instancia real de
   `commands.Bot`, sin conectar a Discord → los 12 cargan sin excepciones.
3. Prueba funcional contra una DB SQLite temporal (no la de producción):
   `init_db`, `get_or_create_guild_config`, `update_guild_config`,
   `is_module_enabled`, `toggle_guild_module`, todos vía `asyncio.to_thread`
   → resultados correctos. Confirmado `PRAGMA journal_mode` = `wal` y
   `busy_timeout` = `5000` aplicados de verdad en la conexión.
4. **Prueba de concurrencia real:** 20 `update_guild_config` lanzados en
   paralelo con `asyncio.gather` contra el mismo guild → las 20 escrituras
   se completaron sin ningún `database is locked`, y el valor final quedó
   consistente (la última escritura en aplicarse ganó, como se espera de
   SQLite con WAL — no hubo corrupción ni excepción).
5. `ModuleToggleView.create(bot=None, guild_id=..., timeout=900)` probado en
   runtime contra la DB temporal → devuelve una View con las 11 opciones de
   módulo correctas (mismo resultado que el código viejo, pero sin bloquear).

---

### 2. `/sync`, `/limpiarsync`, `/recargar` — bypass de permisos (alta)

**Problema:** los tres solo exigían `has_permissions(administrator=True)`,
que Discord valida contra el guild **donde se invoca** el comando, no contra
el guild objetivo. Un admin de cualquier servidor donde esté el bot podía:
`/sync` sin `guild_id` → forzar un resync global de TODOS los servidores;
`/sync guild_id:<id de otro servidor>` o `/limpiarsync guild_id:<id>` →
tocar un servidor que no administra, solo conociendo su ID; `/recargar` →
recargar un cog del proceso completo (afecta a todos los guilds a la vez,
no tiene forma de acotarse a "mi servidor").

**Fix:**
- `/recargar`: se volvió estrictamente owner-only. Se quitaron
  `default_permissions`/`has_permissions` y se agregó
  `@app_commands.check(is_bot_owner)` — mismo patrón que ya usaba
  `/broadcast` en `cogs/owner.py` (`utils/checks.py` ya traía `is_bot_owner`
  desde antes, con el comentario "no uses solo administrator — cualquier
  admin de un guild lo pasaría", pero no estaba conectado a ningún comando
  de `admin.py` todavía).
- `/sync` y `/limpiarsync`: en vez de owner-only puro (que hubiera roto el
  caso de uso legítimo de "un admin arregla su propio servidor"), se agregó
  el helper `_can_target_guild_sync(interaction, target_guild)`: el dueño del
  bot (`OWNER_IDS`) puede targetear cualquier guild; un admin normal solo
  puede targetear **su propio** servidor (`guild_id` vacío/`current`/su
  propio ID). Se aplica como chequeo dentro del cuerpo del comando (no como
  decorador `@app_commands.check`, porque la decisión depende del valor de
  `guild_id`, que los checks de discord.py no reciben ya parseado). El
  branch de `/sync` sin `guild_id` (resync global de todos los servidores)
  ahora exige explícitamente `interaction.user.id in OWNER_IDS`.
- `cogs/admin.py` ganó los imports `OWNER_IDS` (de `config`) e `is_bot_owner`
  (de `utils.checks`).

**Verificación:** `python -m py_compile cogs/admin.py` → sin errores. La
lógica de `_can_target_guild_sync` no tiene efectos secundarios ni toca DB,
se validó por lectura de código (permite dueño siempre; permite admin normal
solo si `target_guild.id == interaction.guild.id`; deniega cualquier otro
caso). **Pendiente de probar en Discord:** que un admin normal de un
servidor A no pueda usar `/sync guild_id:<id de B>` ni `/recargar`, y que sí
pueda seguir usando `/sync guild_id:current` en su propio servidor.

---

### 3. `/fit` bloqueaba el bot entero (alta)

**Problema:** `cogs/eve_online/fit_advisor.py` usa el SDK síncrono
`Anthropic` (no `AsyncAnthropic`) y llamaba `self.client.messages.create(...)`
directo dentro de una corrutina. Mientras esperaba la respuesta de Claude
(varios segundos), el event loop completo quedaba congelado — ningún
comando, en ningún servidor, respondía durante ese tiempo.

**Fix:** `await asyncio.to_thread(self.client.messages.create, model=...,
max_tokens=..., messages=...)`. Cambio mínimo — no se tocó el manejo de
errores existente (`except Exception: return None`, ya señalado como
hallazgo de severidad media en la auditoría por no loguear `e`; queda fuera
de esta ronda).

**Verificación:** `python -m py_compile cogs/eve_online/fit_advisor.py` →
sin errores. No se probó una llamada real a la API de Anthropic (requiere
`ANTHROPIC_API_KEY`, no disponible en este entorno) — la corrección es
estructural (mover una llamada síncrona a un hilo) y de bajo riesgo de
regresión funcional, pero **recomendado probar `/fit` en Discord** antes de
dar por cerrado este punto.

---

### 4. Rutas hardcodeadas en `music.py` (alta)

**Problema:** `YTDL_OPTIONS["cookiefile"]` y la ruta al binario de `deno`
apuntaban literalmente a `/home/alexanderlinares_dev/...` — rompía en
cualquier máquina distinta a la de producción y filtraba el usuario del
sistema del servidor en el repositorio.

**Fix:** nuevas variables en `config.py` (sección "MÚSICA" agregada, antes
`music.py` no leía nada de `config.py`):
- `YTDL_COOKIEFILE = os.getenv("YTDL_COOKIEFILE")` — `None` si no está
  configurada (yt-dlp funciona sin cookies, solo que puede fallar en IP de
  datacenter).
- `YTDL_DENO_PATH = os.getenv("YTDL_DENO_PATH", "deno")` — por defecto
  confía en el `PATH` del proceso; se puede fijar a una ruta absoluta si el
  servicio systemd no la tiene.

`cogs/music.py` importa ambas y las usa en `YTDL_OPTIONS` en vez de los
valores hardcodeados.

**Acción pendiente en el servidor (importante, sin esto `/play` se rompe):**
antes de desplegar, agregar al `.env` de producción:
```
YTDL_COOKIEFILE=/home/alexanderlinares_dev/eve-bot/proyecto-luna/cookies.txt
YTDL_DENO_PATH=/home/alexanderlinares_dev/.deno/bin/deno
```
(son los mismos valores que estaban hardcodeados — el fix solo los mueve de
código a configuración, no cambia el comportamiento en el servidor actual).

**Verificación:** `python -m py_compile config.py cogs/music.py` → sin
errores.

---

### 5. `create_task` no thread-safe en `music.py` (alta)

**Problema:** el callback `after_play` de `FFmpegPCMAudio` corre en el hilo
del `AudioPlayer` de discord.py, no en el hilo del event loop — pero llamaba
`self.bot.loop.create_task(...)` directo. `loop.create_task()` solo es
seguro invocarlo desde el hilo que corre el loop; llamado desde otro hilo
puede competir con el scheduler interno del loop (riesgo real bajo uso
concurrente: varias canciones terminando casi al mismo tiempo en distintos
guilds, cada una con su propio hilo de FFmpeg).

**Fix:** las 2 copias del callback `after_play` (en `_start_playback` y
`_play_next` — ya señalada su duplicación como hallazgo media en la
auditoría, no resuelta en esta ronda) cambiaron
`self.bot.loop.create_task(coro)` por
`asyncio.run_coroutine_threadsafe(coro, self.bot.loop)`, que sí está
diseñado para programarse desde un hilo externo. Se actualizó también el
comentario/docstring de `_start_playback` que documentaba la razón del
`create_task` original (estaba desactualizado respecto al fix).

**Verificación:** `python -m py_compile cogs/music.py` → sin errores. No se
probó reproducción real (requiere conexión de voz a un servidor de Discord),
**recomendado probar `/play` con al menos 2 canciones en cola** para
confirmar que el avance automático a la siguiente canción sigue funcionando
igual que antes.

---

### 6. Paginación de ESI faltante en `/precio` (alta)

**Problema:** `utils.eve_api.fetch_market_orders()` solo pedía la página por
defecto de `/markets/{region}/orders/`; ESI pagina esa respuesta a 1000
órdenes por página (header `X-Pages`). Para un ítem líquido en Jita con
miles de órdenes activas, el bot solo veía una fracción — el "mejor precio"
mostrado por `/precio` podía ser incorrecto sin ningún error visible.

**Fix:** `fetch_market_orders` ahora pide la página 1, lee `X-Pages` del
header de respuesta, y si hay más de una página las pide todas en paralelo
con `asyncio.gather` reutilizando la misma `aiohttp.ClientSession` (evita
handshakes TLS repetidos). Si todo cabe en una página (caso común), el
comportamiento es idéntico al anterior — no hay overhead extra.

**Verificación (contra la API real de ESI, no simulada):**
1. `python -m py_compile utils/eve_api.py` → sin errores.
2. Llamada real a `fetch_market_orders(34, 10000002, "sell")` (Tritanium,
   The Forge) → 108 órdenes devueltas correctamente (caso de una sola
   página, confirma que no se rompió el camino común).
3. Probado también con Skill Injector y Tritanium buy — todos los casos
   probados cayeron en una sola página (ninguno tenía de hecho más de 1000
   órdenes activas en el momento de la prueba), así que el camino
   multi-página no se ejecutó en runtime en esta sesión — la lógica de
   paginación se verificó por lectura de código contra la documentación
   oficial de ESI (header `X-Pages`, parámetro `page`), pero queda
   **pendiente confirmar con un ítem que sí tenga miles de órdenes activas**
   (ej. en un momento de alta actividad de mercado) si se quiere una prueba
   end-to-end del camino multi-página.

---

### 7. Rate-limit de ESI sin manejar en `zkill.py` (alta)

**Problema:** `send_kill_embed` dispara hasta 5 llamadas ESI secuenciales
por killmail (personaje, corp, alianza, nave, sistema vía `get_esi_name`).
`utils.eve_api.fetch_json`/`post_json` no leían los headers
`X-Esi-Error-Limit-Remain`/`-Reset` de ESI ni manejaban el status 420
("error limited"). En una batalla grande con muchas kills simultáneas, esto
podía disparar decenas de llamadas por segundo sin ningún freno, con riesgo
real de que ESI bloquee temporalmente la IP del servidor.

**Fix:** estado global nuevo en `utils/eve_api.py`
(`_esi_error_limit_remain`, `_esi_error_limit_reset_at`), actualizado en
cada respuesta de ESI vía `_update_esi_error_limit(headers)`. Antes de cada
request a `ESI_BASE` (`fetch_json`, `post_json`, y cada página de
`fetch_market_orders`), `_wait_for_esi_error_budget()` revisa si el cupo de
errores está casi agotado (≤3 restantes) y, si es así, espera hasta que
ESI indique que se resetea la ventana antes de seguir — en vez de seguir
insistiendo hasta el 420. Si de todas formas llega un 420, se loguea como
warning distinguible ("ESI error-limited") y se retorna `None` igual que
cualquier otro fallo. No afecta a zKillboard (esas respuestas no traen estos
headers; el código no falla si faltan, simplemente no actualiza el estado).

**Verificación (contra ESI real):**
1. `python -m py_compile utils/eve_api.py` → sin errores.
2. `get_esi_name(30000142, "system")` en vivo → devuelve "Jita" 
   correctamente, y se confirmó que `_esi_error_limit_reset_at` pasó de
   `0.0` a un valor real (`time.monotonic() + X-Esi-Error-Limit-Reset`) tras
   la llamada — prueba directa de que el header se está leyendo y aplicando,
   no solo que el código no rompe.
3. No se forzó un 420 real (requeriría agotar el cupo real de la API,
   arriesgando el rate-limit real de ESI sin necesidad) — el manejo del
   status 420 se verificó por lectura de código, replicando el mismo patrón
   ya usado para otros status no-200 en el mismo archivo.

---

### Archivos tocados (esta sesión completa)

| Archivo | Cambio |
|---------|--------|
| `database.py` | 90 call sites externos + internos migrados a `asyncio.to_thread`; `PRAGMA journal_mode=WAL` + `busy_timeout=5000` vía `event.listens_for` |
| `cogs/admin.py` | Llamadas a DB vía `to_thread`; `_module_active`/`_get_config_channel` async; `ModuleToggleView.create()` factory async; `_can_target_guild_sync`; `/recargar` owner-only; `/sync`/`/limpiarsync` restringidos a guild propio salvo dueño |
| `cogs/moderation.py` | Llamadas a DB vía `to_thread`; `import asyncio` agregado |
| `cogs/welcome.py` | Ídem |
| `cogs/autorole.py` | Ídem |
| `cogs/roles.py` | Llamadas a DB vía `to_thread`; los 2 `SessionLocal()` crudos extraídos a `_touch_member_activity`/`_get_guild_activity_map` |
| `cogs/prestige.py` | Llamadas a `PrestigeService` vía `to_thread`; `SessionLocal` crudo reemplazado por `PrestigeService.get_points()` |
| `cogs/social.py` | Llamadas a DB vía `to_thread` |
| `cogs/eve_online/events_eve.py` | Ídem |
| `cogs/eve_online/zkill.py` | Llamadas a DB vía `to_thread` |
| `cogs/eve_online/fit_advisor.py` | Llamada a Anthropic vía `to_thread` |
| `cogs/owner.py` | Llamada a DB vía `to_thread` |
| `cogs/music.py` | Rutas de `cookiefile`/`deno` movidas a `config.py`; `create_task` → `run_coroutine_threadsafe` en ambos `after_play` |
| `services/prestige_service.py` | `add_prestige`/`reset_prestige` separan I/O de DB (hilo) de I/O de Discord (event loop); nuevo `get_points()` |
| `services/autorole_service.py` | Llamadas a DB vía `to_thread`; `import asyncio` agregado |
| `services/automod_service.py` | Llamadas a DB vía `to_thread` |
| `services/logging_service.py` | Llamada a DB vía `to_thread`; `import asyncio` agregado |
| `utils/checks.py` | Llamada a DB vía `to_thread`; `import asyncio` agregado |
| `utils/command_sync.py` | Llamada a DB vía `to_thread`; `import asyncio` agregado |
| `utils/eve_api.py` | `fetch_market_orders` con paginación completa; tracking de error-limit de ESI en `fetch_json`/`post_json`/`fetch_market_orders` |
| `config.py` | Nueva sección MÚSICA: `YTDL_COOKIEFILE`, `YTDL_DENO_PATH` |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación (resumen global)

1. `python -m py_compile` sobre los ~35 `.py` del proyecto → sin errores.
2. Los 12 cogs (11 módulos activos + `cogs.owner`) cargan correctamente
   contra una instancia real de `commands.Bot`, sin conectar a Discord.
3. Pruebas funcionales en runtime contra DB temporal: lecturas/escrituras
   async, `PRAGMA` confirmados, 20 escrituras concurrentes sin
   `database is locked`, `ModuleToggleView.create()` con datos reales.
4. Pruebas en runtime contra ESI real: `fetch_market_orders` (single-page
   confirmado, multi-page verificado por código), `get_esi_name` con
   tracking de error-limit confirmado leyendo headers reales.
5. **Pendiente de probar en Discord real (no se puede simular desde acá):**
   `/sync`/`/limpiarsync`/`/recargar` con un usuario que NO sea el dueño del
   bot; `/fit`; `/play` con cola de 2+ canciones; `/precio` con un ítem de
   muy alto volumen si se quiere forzar el camino multi-página de ESI.

### Estado

Los 7 puntos de esta entrada (9 hallazgos alta) implementados en working
tree de `server-oracle`, pendiente de commit/push/pull/reinicio en Oracle.
**Antes de desplegar:** agregar `YTDL_COOKIEFILE` y `YTDL_DENO_PATH` al
`.env` de producción (punto 4) — sin eso, `/play` se queda sin cookies ni
ruta a `deno` y puede fallar en la IP de datacenter.

Quedan pendientes los 33 hallazgos de severidad media/baja de la auditoría
original (entrada "(octava)"), sin tocar en esta ronda.

---

## 2026-07-21 (octava) — Incidente `/sync` (401 + rate limit) y auditoría técnica completa (42 hallazgos)

### Motivo

El usuario pegó el log en vivo de `journalctl -u lunabot -f` mostrando dos
síntomas simultáneos en producción (Oracle Cloud): el comando `/sync` no
respondía (`CommandInvokeError: ... HTTPException: 401 Unauthorized (error
code: 50027): Invalid Webhook Token`) y Discord aplicando rate limit
repetido (`429 ... Retrying in 431.81 seconds`) en cada reinicio del
proceso; además, en un servidor concreto los comandos habían dejado de
aparecer. Pidió diagnóstico y, a continuación, actuar como auditor completo
del proyecto: bugs, comentarios/documentación desincronizados, malas
prácticas y redundancia, sobre **todo** el código — no solo el incidente.

Esta entrada cubre ambas partes: la causa raíz del incidente (con fix ya
aplicado) y el resultado íntegro de la auditoría posterior (diagnóstico,
sin aplicar todavía — se resuelve en próximas sesiones a partir de esta
lista).

---

### Parte 1 — Incidente: `/sync` no responde + 429 persistente (RESUELTO)

**Causa raíz:** `on_ready()` en `main.py` se disparaba pensando que corría
"una sola vez" (así lo decía su propio docstring), pero discord.py dispara
`on_ready` en **cada conexión y reconexión** del gateway (resume tras
caída de red, restart, etc.), no solo al arrancar. Cada disparo relanzaba
el ciclo completo: `clear_global_commands()` + `sync_guild_commands()`
para los 7 guilds del bot. Eso agotaba rápido el rate-limit "anti-abuso"
que Discord aplica al endpoint de bulk-overwrite de comandos cuando detecta
muchas actualizaciones en poco tiempo — de ahí los `429` con
`Retrying in 431.81 seconds` repetidos en cada reinicio.

**Por qué `/sync` daba 401 Invalid Webhook Token:** `/sync` comparte el
mismo bucket HTTP que el sync automático de `on_ready`. Si el bot ya
estaba en cola de 429 por el ciclo anterior, la ejecución manual de
`/sync` quedaba atascada esperando ese mismo cupo. El token de webhook de
una interacción expira a los ~15 minutos; si la espera acumulada superaba
eso, `interaction.followup.send(...)` fallaba con 401 — y como ese envío
vivía dentro del propio bloque `except` (que también intentaba mandar un
followup de error), la excepción se escapaba sin control y terminaba como
`CommandInvokeError` en el log.

**Por qué un servidor se quedó sin comandos:** `sync_guild_commands()`
atrapa cualquier excepción y solo la loguea — si el sync de ese guild
puntual caía justo en la ventana de 429, fallaba en silencio, sin ningún
rastro visible para el admin del servidor.

**Fix aplicado:**

| Archivo | Cambio |
|---------|--------|
| `main.py` | Flag `_initial_sync_done` a nivel de módulo. `on_ready()` sigue logueando la conexión siempre, pero el bloque pesado (`clear_global_commands` + sync de todos los guilds) solo corre la primera vez; reconexiones posteriores lo omiten. |
| `cogs/admin.py` | `import logging` agregado. El `except` de `/sync` ahora envuelve el `followup.send()` de error en su propio `try/except discord.HTTPException`, así que si el token ya expiró, se loguea en vez de propagar un `CommandInvokeError` sin control. |

**Nota técnica descartada:** se consideró mover el sync a `setup_hook()`
(que sí corre garantizado una sola vez) en vez de usar un flag en
`on_ready`, pero `setup_hook()` corre **antes** de conectar al gateway —
`bot.guilds` todavía estaría vacío ahí. El guard-flag en `on_ready` es el
fix correcto para este caso.

**Verificación:** `python -m py_compile main.py cogs/admin.py` → sin
errores. **Pendiente:** desplegar y confirmar en `journalctl -u lunabot -f`
que una reconexión del gateway (o un simple restart) ya no repite el log
`sync final subió N comandos` para los 7 guilds — debe aparecer una sola
vez por arranque real del proceso.

**Estado:** Implementado en working tree de `server-oracle`, pendiente de
commit/push/pull/reinicio en Oracle. Importante: este fix no revierte el
rate-limit ya activo en el momento del incidente (eso lo controla Discord
y expira solo) — solo evita que se repita en el futuro.

---

### Parte 2 — Auditoría técnica completa

**Metodología:** 4 revisiones independientes en paralelo, una por área,
cada una leyendo los archivos completos (no fragmentos): (1) núcleo e
infraestructura, (2) administración y moderación, (3) EVE Online, (4)
música e integraciones externas. Cubre los 34 archivos `.py` del proyecto
(~8421 líneas). Los hallazgos de mayor severidad y los de seguridad se
verificaron manualmente contra el código real antes de incluirse aquí
(en particular: el bypass de permisos de `/sync`/`/limpiarsync`/`/recargar`,
la duplicación de logs en `logging_service.py`, las rutas hardcodeadas de
`music.py`, y la falta de `PRAGMA` en `database.py`).

**Resumen:** 42 hallazgos — 9 de severidad alta, 23 media, 10 baja. Nada de
esto se aplicó todavía; queda documentado para resolver a partir de esta
lista, priorizando por severidad.

#### 2.1 — Núcleo e infraestructura (`main.py`, `config.py`, `database.py`, `utils/command_sync.py`, `utils/checks.py`, `utils/helpers.py`)

| Sev. | Ubicación | Hallazgo |
|------|-----------|----------|
| Alta | `database.py` (todo el módulo) | I/O de SQLite 100% síncrono llamado directo desde handlers `async` (`cogs/moderation.py:64`, `cogs/admin.py:459`, etc.) sin `run_in_executor` — cada consulta bloquea el event loop completo del bot para todos los guilds, no solo el que la disparó. |
| Media | `database.py:15-19` | Engine sin `PRAGMA journal_mode=WAL` ni `busy_timeout` (solo `check_same_thread=False`). Con varias escrituras concurrentes (prestige, warnings, automod) puede dar `OperationalError: database is locked`. |
| Media | `database.py:246-259` | `get_or_create_guild_config` cachea la instancia `GuildConfig` en sí (no una copia) vía `lru_cache`. Mutarla directo en vez de pasar por `update_guild_config` corrompería el caché compartido silenciosamente. Trampa de diseño, no explotada hoy. |
| Media | `database.py:281` | `update_guild_config` invalida el caché de **todos** los guilds (`cache_clear()` global), no solo el modificado. |
| Media | `database.py:463-489` | `add_social_subscription` hace check-then-insert sin capturar `IntegrityError`, a diferencia de `toggle_guild_module` (línea 414-425) ante la misma race. Doble invocación concurrente propaga el error crudo al usuario. |
| Baja | `database.py:497-514` | `remove_social_subscription` usa el input del usuario tal cual en un `ilike()`; comodines SQL (`%`, `_`) sin escapar pueden matchear filas no deseadas. |
| Media | `config.py:28,32,41,88` | `int()` sin manejo de error sobre `OWNER_ID`/`OWNER_IDS`/`OWNER_GUILD_ID`/`EVE_CORP_ID`: un valor no numérico en `.env` crashea con `ValueError` críptico en vez de un error de configuración claro. |
| Media | `config.py:60-67` | Comentario dice que `Path.resolve()` "evita problemas si el bot corre desde otro directorio", pero si `DATABASE_PATH` es relativa, `resolve()` la resuelve contra el `cwd` actual (no `BASE_DIR`) — reintroduce el bug que el comentario dice prevenir. |
| Baja | `main.py`, antes de `bot.start()` | Sin validación de `DISCORD_TOKEN`; si falta, el fallo ocurre dentro de discord.py/aiohttp con traceback poco claro. |
| Baja | `utils/command_sync.py` (múltiples líneas) | Logging `[sync-debug]` a nivel `INFO` permanentemente activo — ruido significativo en cada sync. Debería ser `logger.debug`. |
| Baja | `database.py:617-644` | `except Exception: pass` silencioso en migraciones de `init_db()`: si falla por algo distinto a "columna ya existe" (DB bloqueada, permisos, disco lleno), el error desaparece sin rastro. |
| Baja | `utils/helpers.py:61` | Docstring de `describe_order_count` apunta a `cogs/prices.py`; el archivo real es `cogs/eve_online/prices.py` desde que se movió a subcarpeta. |

#### 2.2 — Administración y moderación (`cogs/admin.py`, `cogs/moderation.py`, `cogs/roles.py`, `cogs/welcome.py`, `cogs/autorole.py`, `services/autorole_service.py`, `services/automod_service.py`, `services/logging_service.py`)

| Sev. | Ubicación | Hallazgo |
|------|-----------|----------|
| **Alta** | `cogs/admin.py:655-723` (`/sync`, `/limpiarsync`) | Solo exigen `has_permissions(administrator=True)`, que valida contra el guild **donde se invoca**, no el guild objetivo. `utils/checks.py:26-39` ya define `is_bot_owner` justo para este caso ("no uses solo administrator — cualquier admin de un guild lo pasaría") pero no se usa aquí. Un admin de cualquier servidor pequeño puede forzar un resync global de todos los servidores o tocar un guild ajeno por ID. |
| Media-Alta | `cogs/admin.py:624-653` (`/recargar`) | Mismo patrón: `reload_extension`/`load_extension` afecta al proceso completo (todos los guilds) pero solo exige `administrator=True` local en vez de `is_bot_owner`. |
| Media | `services/logging_service.py:110-118` | **Bug confirmado y verificado:** si `admin=True` y `admin_logs_channel` no está configurado, `get_and_send(None)` devuelve `False` de inmediato y las dos condiciones siguientes evalúan ambas a verdadero — el mismo log se publica dos veces en `mod_logs`. Afecta al caso más común (servidor que solo configuró `mod_logs_channel`). |
| Media | `cogs/moderation.py:252-253` | Comentario ("solo logueamos en admin_logs para no saturar mod_logs") desincronizado con el bug anterior: sin `admin_logs_channel`, el aviso también termina en `mod_logs`, y duplicado. |
| Media | `cogs/admin.py:404-405, 1178-1282` | Docstring de la clase `Admin` documenta comandos de prefijo (`!modulos`, `!recargar`, etc.) que no existen en ningún `@commands.command` del repo. `_show_config`, `_set_setting`, `_set_module` (~110 líneas) nunca se invocan. |
| Media | `cogs/admin.py:85-196` | `ChannelTypeSelect`/`ChannelSelect`/`ChannelSelectView` nunca se instancian (`/config channel` usa autocompletado, no este flujo). Duplica su propio `key_map` (158-167) en vez de `CHANNEL_TYPE_CONFIG` (33-42). |
| Media | `cogs/admin.py:1215-1223` | `_set_setting.channel_keys` es una **tercera** copia del mapeo tipo-de-canal → columna, y ya le falta `"social"` — evidencia del drift por mantener 3 diccionarios equivalentes. |
| Media | `cogs/moderation.py:444-565` (kick/ban/softban/timeout) | Los mismos 3 checks de jerarquía (vs. invocador, vs. bot, permiso del bot) están copy-pasteados 4 veces en vez de un helper común. |
| Baja | `cogs/moderation.py:586-618` (`purge`, `slowmode`) | Sin verificar permiso propio del bot ni try/except; si falla, la interacción diferida queda sin respuesta visible. Sin límites de rango en `amount`/`seconds`. |
| Baja | `cogs/welcome.py:79` | `canal.send(mensaje)` sin `allowed_mentions`: un admin que configure `@everyone`/`@here` literal en el mensaje de bienvenida produce mass-ping en cada ingreso. |

#### 2.3 — EVE Online (`cogs/eve_online/zkill.py`, `prices.py`, `fit_advisor.py`, `events_eve.py`, `utils/eve_api.py`)

| Sev. | Ubicación | Hallazgo |
|------|-----------|----------|
| **Alta** | `cogs/eve_online/fit_advisor.py:62` | `self.client.messages.create(...)` usa el SDK **síncrono** de Anthropic (no `AsyncAnthropic`) dentro de una corrutina, sin `run_in_executor`/`to_thread`. Cada `/fit` bloquea el event loop completo del bot (todos los guilds) mientras espera la respuesta de Claude. |
| **Alta** | `cogs/eve_online/prices.py:116-117`, `utils/eve_api.py:245-260` | Sin paginación de `/markets/{region}/orders/` de ESI (pagina a 1000 órdenes, header `X-Pages`). Para un ítem líquido en Jita con miles de órdenes, el bot solo ve una fracción — el "mejor precio" mostrado puede ser incorrecto sin ningún error visible. |
| **Alta** | `cogs/eve_online/zkill.py:240-247`, `utils/eve_api.py` | `send_kill_embed` dispara hasta 5 llamadas ESI secuenciales por killmail; `fetch_json` no lee `X-Esi-Error-Limit-Remain`/`-Reset` ni aplica backoff ante 420 (solo warning + `None`, sin cachear el fallo). En una batalla grande, riesgo real de bloqueo temporal de IP por parte de ESI. |
| Media | `cogs/eve_online/zkill.py:219-229` | Bug de lógica: si una killmail matchea tanto un loss como un kill de la watchlist (dos entidades del mismo guild), `any_loss and not zkill_show_losses` corta la notificación completa aunque el match de tipo kill debería mostrarse igual. |
| Media | `cogs/eve_online/zkill.py:274` | Footer del embed dice "zKillboard Websocket"; el mecanismo real es el polling R2Z2 (el websocket fue abandonado, según los propios comentarios del archivo en líneas 17-31 y 54-57). Confunde a usuarios y a quien mantenga el código. |
| Baja | `utils/eve_api.py:22, 263-272` | `fetch_zkill_recent` con docstring falsa ("lo usa zkill.py con APScheduler" — no existe APScheduler en el proyecto); código muerto, igual que `ZKILL_WS_URL`. |
| Media | `utils/eve_api.py:52-53,73-74`, `events_eve.py:108` | `fetch_json`/`post_json`/`fetch_feed` abren una `aiohttp.ClientSession` nueva por request en vez de reutilizar conexiones; patrón triplicado, y `zkill.py`/`events_eve.py` reimplementan su propio fetch en vez de reusar `utils/eve_api.py`. |
| Media | `cogs/eve_online/events_eve.py:88` | `sorted(...)` mezcla fechas tz-aware (parseadas con `%z`) con el fallback naive `datetime.utcnow()` — puede lanzar `TypeError` y matar el ciclo del `tasks.loop` silenciosamente. |
| Baja | `cogs/eve_online/zkill.py:88-141` | Un JSON corrupto en el body cae al mismo `except Exception` genérico que un error de red, aplicando el mismo backoff (hasta 300s) sin distinguir "red" de "parseo" — puede pausar el consumo de killmails nuevas varios minutos. |
| Baja | `cogs/eve_online/prices.py:116-117` | Fetch de compra/venta secuencial (`await` uno tras otro) en vez de `asyncio.gather` — duplica la latencia percibida. |
| Baja | `cogs/eve_online/fit_advisor.py:73-75` | `except Exception: pass` sin el logging que el propio comentario del archivo pide ("en producción se recomienda loguear el error"); `logging` ni siquiera está importado ahí. |

#### 2.4 — Música e integraciones externas (`cogs/music.py`, `prestige.py`, `donate.py`, `social.py`, `timestamps.py`, `lunaGG.py`, `owner.py`, `services/prestige_service.py`, `utils/kick_api.py`, `pubg_api.py`, `riot_api.py`, `twitch_api.py`, `youtube_rss.py`)

| Sev. | Ubicación | Hallazgo |
|------|-----------|----------|
| **Alta** | `cogs/music.py:41` | `cookiefile` y la ruta al binario de `deno` hardcodeadas a `/home/alexanderlinares_dev/...` — en vez de `os.getenv(...)` como el resto de `config.py`. Rompe portabilidad y filtra el usuario del sistema de producción en el repo. |
| **Alta** | `cogs/music.py:175, 219-221` | El callback `after_play` de `FFmpegPCMAudio` corre en el hilo del reproductor de audio, no el del event loop, pero llama a `self.bot.loop.create_task()` directo (no thread-safe). Debería ser `asyncio.run_coroutine_threadsafe`. |
| Media | `cogs/music.py:151-233` | `_start_playback` y `_play_next` duplican casi línea por línea el mismo callback/envío de mensajes — ya divergieron (uno pasa `actor=`, el otro no). |
| Media | `cogs/music.py:399` | Sin límite de tamaño de cola ni de descargas — un usuario puede saturar disco encolando `/play` en bucle. |
| Media | `services/prestige_service.py:41,46` | `add_prestige` resuelve el mismo `member` dos veces (llamada extra a la API) y usa `except: member = None` desnudo, ocultando cualquier error. |
| Media | `services/prestige_service.py:82` | `except discord.Forbidden: pass` al fallar el baneo automático, sin log ni aviso — a diferencia del resto del archivo, que sí usa `LoggingService`. |
| Media | `utils/kick_api.py`, `twitch_api.py`, `riot_api.py`, `pubg_api.py` | Redundancia confirmada: patrón OAuth client-credentials (`_ensure_token`, `_token`/`_token_expires_at`, clase `*APIError`) duplicado 1:1 entre Kick y Twitch; helper `_get()` y traducción de status HTTP duplicados entre Riot y PUBG. Un módulo base compartido eliminaría ~4 copias de la misma lógica. |
| Baja | `cogs/music.py:299` | `_connect_voice` solo reintenta ante `TimeoutError`, no ante `discord.ClientException` por conexión duplicada. |
| Baja | `cogs/prestige.py:85` | `/prestigioup` sin tope superior de puntos (solo valida `> 0`). |

---

### Archivos tocados (esta sesión)

| Archivo | Cambio |
|---------|--------|
| `main.py` | Fix del incidente: flag `_initial_sync_done` para que `on_ready` no relance el sync completo en cada reconexión |
| `cogs/admin.py` | Fix del incidente: `import logging`; `/sync` no propaga excepción si el followup falla por token expirado |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile main.py cogs/admin.py` → sin errores (fix del incidente).
2. Los hallazgos de mayor severidad y los de seguridad de la auditoría (bypass de permisos en `/sync`/`/recargar`, duplicación de logs, rutas hardcodeadas, falta de `PRAGMA` en SQLite) se releyeron manualmente contra el código real antes de documentarlos aquí — no son solo lo que reportaron los sub-agentes de la auditoría sin verificar.
3. **Pendiente:** todo lo de la Parte 2 sigue sin aplicarse. Próxima sesión: priorizar por severidad (empezar por los 9 hallazgos de severidad alta) y resolver de a poco, actualizando esta bitácora en cada tanda.

### Estado

Parte 1 (incidente): implementado, pendiente de commit/push/pull/reinicio en Oracle.
Parte 2 (auditoría): diagnóstico completo y documentado, **nada aplicado todavía** — queda como checklist para las próximas sesiones de trabajo.

---

## 2026-07-21 (séptima) — `format_isk` abrevia M/B + fix `pyproject.toml` sin `rapidfuzz`

### Motivo

El usuario pidió que las cantidades grandes de ISK (frecuentes en `/precio`
y en los killmails de `/zkill`) se muestren abreviadas para que sean
legibles: a partir de 1.000.000 ISK como `M`, y a partir de 1.000.000.000
ISK (mil millones) como `B` — cada escalón de 3 ceros, igual que el propio
cliente de EVE Online. Se aclaró explícitamente con el usuario porque su
primer mensaje sugería un umbral de B distinto (1.000.000 de M en vez de
1.000 de M), que en la práctica casi nunca se alcanzaría.

De paso quedó pendiente de la ronda anterior (`/precio` con fuzzy match):
`rapidfuzz` se había agregado a `requerimientos.txt` pero no a
`pyproject.toml`/`uv.lock`, el mismo bug que ya documenta este archivo para
`pytesseract`/`Pillow` en una entrada anterior. Se corrige ahora.

### Cambio: `format_isk` (`utils/helpers.py`)

- `< 1.000.000` → sin cambios, `"1,500.50 ISK"`.
- `>= 1.000.000` → `"1.50M ISK"`.
- `>= 1.000.000.000` → `"1.50B ISK"`.
- **Caso límite corregido durante la prueba:** `999,999,999 / 1,000,000` con
  2 decimales redondea a `1000.00`, lo que mostraba `"1,000.00M ISK"` en vez
  de subir a B. Se agregó una comprobación: si el valor escalado a M
  redondea a >= 1000, se recalcula en B.
- Como todos los llamadores (`cogs/eve_online/prices.py`,
  `cogs/eve_online/zkill.py`, `cogs/admin.py` en `/config show`) ya usaban
  esta misma función, el cambio los cubre a los tres sin tocarlos.

### Fix: `rapidfuzz` faltaba en `pyproject.toml`/`uv.lock`

`uv sync` (método recomendado en la guía de instalación) lee
`pyproject.toml`/`uv.lock`, no `requerimientos.txt`. Se agregó
`rapidfuzz>=3.9.0` a `pyproject.toml` y se regeneró `uv.lock` con
`uv lock`. En el servidor real el `.venv` resultó estar creado con el
método tradicional (`python3 -m venv` + `pip`, Opción B de la guía), así
que no bloqueó el deploy de la ronda anterior, pero queda corregido para
quien use `uv sync` en el futuro.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `utils/helpers.py` | `format_isk` abrevia M/B con manejo del caso límite de redondeo |
| `pyproject.toml` | Agregado `rapidfuzz>=3.9.0` a `dependencies` |
| `uv.lock` | Regenerado con `uv lock` (incluye `rapidfuzz` 3.14.5) |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todo el proyecto + `import main` → sin errores.
2. `format_isk` probado con 13 casos (incluyendo 0, `None`, justo bajo 1M,
   justo bajo 1B, negativos, y el caso límite de redondeo `999,999,999` →
   confirmado que ahora da `1.00B ISK` en vez de `1,000.00M ISK`).
3. `uv lock` corrió sin conflictos, `rapidfuzz` aparece en `uv.lock`.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle. El fix de
`pyproject.toml`/`uv.lock` no requiere ninguna acción extra en el servidor
más allá del deploy normal (el `.venv` ya tiene `rapidfuzz` instalado ahí
desde la ronda anterior).

---

## 2026-07-21 (sexta) — `/precio`: fuzzy match ("¿quisiste decir?"), parámetro `sistema`, embed enriquecido

### Motivo

El usuario mostró un bot de referencia (MarketBot) y pidió que `/precio` se
comportara igual: sugerir el ítem correcto cuando el nombre no coincide
exacto (ej. "pionner" → "¿quisiste decir Pioneer?"), poder elegir el
sistema/hub de mercado a consultar (no solo Jita fijo), y un embed con
Sell/Buy mostrando cantidad de órdenes + volumen total + lowest/average.

### Por qué hacía falta infraestructura nueva

ESI (la API oficial de EVE) no tiene búsqueda flexible: `/universe/ids/`
exige coincidencia EXACTA de nombre (ya documentado así en el código
existente). Tampoco permite consultar mercado por sistema, solo por región
(aunque cada orden sí trae `system_id`, filtrable del lado del bot). Ninguna
de las dos cosas se podía resolver solo llamando a ESI distinto — hubo que
construir un índice propio y una tabla de hubs.

### Diseño implementado

**Índice local de items + fuzzy match** (`utils/eve_api.py`):
- `refresh_market_item_index()`: trae todos los `type_id` con mercado activo
  vía `/markets/prices/` (16,002 en la prueba real) y resuelve sus nombres
  en lotes de 1000 vía `/universe/names/` (límite de ESI por request).
  Se refresca 1 vez al día con `@tasks.loop(hours=24)` en `Prices.cog_load`
  (mismo patrón que `zkill.py`/`social.py` en el propio paquete).
- `find_item_match(query)`: exacto (insensible a mayúsculas) primero: si no
  hay, fuzzy match contra todo el índice con `rapidfuzz` (nueva dependencia).
  Score >= 70 se acepta como sugerencia; por debajo se descarta como
  demasiado incierto.
- **Ajuste tras probar contra el índice real (16k items):** el scorer inicial
  (`fuzz.WRatio`) le daba a "pionner" un mejor match con "Executioner" que
  con "Pioneer", porque WRatio pondera coincidencias parciales/substring —
  mal criterio para nombres cortos de items. Se cambió a `fuzz.ratio`
  (comparación de cadena completa), que sí prioriza "Pioneer" (71.4 vs 55.6
  de "Executioner"). Verificado con la API real, no solo con un índice de
  prueba armado a mano.
- Si el índice está vacío (bot recién arrancado, sin refresh todavía) o no
  hay ningún candidato razonable, `/precio` cae a una resolución exacta en
  vivo contra ESI (`search_item_type`, el comportamiento de antes) antes de
  rendirse.

**Parámetro `sistema`** (`EVE_HUBS` en `utils/eve_api.py`):
- Tabla estática con los 5 hubs comerciales grandes de EVE (IDs estables,
  no cambian): Jita (`system_id` 30000142, región The Forge 10000002),
  Amarr (Domain), Dodixie (Sinq Laison), Rens (Heimatar), Hek (Metropolis).
- `/precio` gana el parámetro `sistema` con esos 5 como choices fijos
  (default: Jita). Las órdenes se piden por región (única forma que permite
  ESI) y se filtran client-side por `system_id` del hub elegido.
- `EVE_REGION_JITA` (config.py) quedó sin uso tras este cambio — se eliminó
  del código; sigue en `.env` pero ya no se lee (inofensivo, se puede borrar
  cuando se quiera).

**Embed enriquecido** (`cogs/eve_online/prices.py`):
- `summarize_orders` ahora también suma `volume_remain` de las órdenes
  (antes solo daba `best`/`average`/`count`).
- Título = nombre del ítem resuelto, descripción "Price information for
  {hub}", campo de advertencia solo si no fue coincidencia exacta, y
  bloques **Sell**/**Buy** con `(N orders, M items)` + Lowest/Highest +
  Average — mismo formato que la referencia.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `requerimientos.txt` | `rapidfuzz>=3.9.0` |
| `utils/eve_api.py` | `EVE_HUBS`, índice local (`_market_item_index`, `fetch_market_type_ids`, `resolve_type_names`, `refresh_market_item_index`, `market_item_index_size`), `find_item_match()` |
| `cogs/eve_online/prices.py` | Reescrito: parámetro `sistema`, fuzzy match, filtrado por `system_id`, `summarize_orders` con volumen, embed nuevo, tarea `refresh_item_index` |
| `config.py` | Eliminado `EVE_REGION_JITA` (sin uso, reemplazado por `EVE_HUBS`) |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todo el proyecto + `import main` → sin errores.
2. `find_item_match` probado con índice simulado (3 items) y luego con el
   **índice real de ESI** (16,002 items): `"pionner"` → `Pioneer` (score
   71.4), `"raven"` → exacto, `"megatron"` → `Megathron` (82.4).
3. `summarize_orders` probado con datos simulados que replican el ejemplo
   del usuario: da exactamente `1,395 items` de volumen en Sell, igual que
   la referencia.
4. Flujo completo probado contra ESI real: índice cargado → fuzzy match de
   "pionner" → `type_id` de Pioneer → órdenes de la región de Jita → filtro
   a Jita el sistema exacto (36 de 51 órdenes de venta eran de Jita, el
   resto de otros sistemas de The Forge) → lowest/highest calculados.
5. **Pendiente:** probar `/precio` de verdad en Discord (el flujo completo
   vía slash command, con el embed final) y confirmar que la tarea de
   refresco diario arranca sin bloquear la carga del bot.

### Limitación conocida (no bloqueante)

`fuzz.ratio` no maneja bien typos por transposición de letras (ej. "ravne"
en vez de "raven" puede matchear con otra palabra parecida en vez de
"Raven"). No se resolvió porque el caso concreto pedido (`pionner` →
`Pioneer`) sí funciona correctamente; si en el futuro se necesita más
precisión, evaluar combinar varios scorers de rapidfuzz o Damerau-Levenshtein.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle. `rapidfuzz`
debe instalarse en el venv del servidor (`pip install -r requerimientos.txt`
o `uv sync`) antes de reiniciar el bot.

---

## 2026-07-21 (quinta) — Retroalimentación al alternar módulos + confirmación al desactivar `admin`

### Motivo

El usuario pidió dos cosas sobre el flujo de activar/desactivar módulos
(menú de `/config module`, `/togglemodulo`, y el asistente al invitar):

1. Que el bot devuelva un mensaje con información real al activar/desactivar
   un módulo (ejemplo dado: "activas welcome" debería decir algo sobre qué
   hace ese módulo, no solo "activado").
2. Una advertencia si se desactiva `admin`, explicando que es importante y
   cómo reactivarlo — para que nadie lo apague por descuido y se quede sin
   poder usar, por ejemplo, `/config show`.

### Por qué `admin` es distinto a cualquier otro módulo

Apagar `admin` es la única acción de este tipo que es potencialmente
**irreversible por slash command**: ese módulo controla `/config`,
`/togglemodulo`, `/modulos`, `/ayuda`, `/estado`, `/recargar`, `/sync` y
`/limpiarsync`. Si se desactiva, esos comandos desaparecen del servidor (lo
mismo que loguean los `sync-debug` cuando un módulo se apaga) y no queda
ningún comando para volver a prenderlo — la única salida es expulsar y
reinvitar al bot (dispara el asistente de nuevo) o pedirle al dueño del bot
que lo reactive manualmente en la base de datos. Por eso, a diferencia de
cualquier otro módulo, no se alterna directo: se pide confirmación explícita
primero.

### Cambios

| Pieza | Detalle |
|-------|---------|
| `cogs/admin.py` → `_member_is_admin()` | Función libre, extraída de `ModuleToggleSelect._can_manage` (ahora eliminado) para reutilizarse también en `ConfirmDisableAdminView`. |
| `cogs/admin.py` → `ADMIN_MODULE_COMMANDS` | Lista de los comandos que controla el módulo `admin`, usada en el texto de advertencia. |
| `cogs/admin.py` → `ConfirmDisableAdminView` | Vista nueva con botones "Sí, desactivar admin" (danger) / "Cancelar". Confirmar aplica el toggle + sync (con el mismo patrón `defer()` → `edit_original_response()` del fix anterior de rate limit); cancelar vuelve a mostrar `ModuleToggleView` sin tocar nada. |
| `cogs/admin.py` → `ModuleToggleSelect.callback` | Si el módulo elegido es `admin` y se está por apagar, en vez de alternar muestra la advertencia + `ConfirmDisableAdminView`. Para el resto de módulos, el mensaje de confirmación ahora incluye la descripción del módulo (de `MODULE_DESCRIPTIONS`, ej. "Mensaje automático y personalizable para nuevos miembros" al activar `welcome`) y el ícono ✅/❌. |
| `cogs/admin.py` → `togglemodulo_slash` | Mismo resguardo: si `module_name` es `admin` y se está por apagar, pide confirmación con la misma vista en vez de aplicar el toggle directo. El mensaje de éxito normal también gana la línea de descripción. |

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/admin.py` | `_member_is_admin()`, `ADMIN_MODULE_COMMANDS`, `ConfirmDisableAdminView`, `ModuleToggleSelect.callback` con rama de advertencia + descripción, `togglemodulo_slash` con el mismo resguardo |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todo el proyecto → sin errores.
2. `python -c "import main"` con el venv del proyecto → import limpio (confirma que las clases nuevas no rompen nada que main.py importa de `cogs.admin`).
3. **Pendiente:** probar en Discord — activar un módulo cualquiera y confirmar que el mensaje trae su descripción; intentar desactivar `admin` desde el menú y desde `/togglemodulo admin` y confirmar que ambos caminos piden confirmación antes de aplicar el cambio, y que "Cancelar" deja `admin` intacto.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle.

---

## 2026-07-21 (cuater) — AutoMod: detección de "ola de canales" (cuenta comprometida / self-bot)

### Motivo

El usuario pidió mejorar el módulo de AutoMod/OCR empezando por lo de mayor
prioridad, con un objetivo concreto: que el bot detecte con precisión cuando
una **cuenta comprometida o un self-bot** se pone a mandar spam — el
escenario clásico es una cuenta hackeada reenviando el mismo (o casi el
mismo) link/imagen de scam a varios canales del servidor en segundos.

Antes de tocar código se había hecho un análisis del módulo de OCR
(`services/automod_service.py`) con una lista de mejoras priorizadas (ver
entrada anterior... nota: ese análisis fue solo verbal en la conversación,
no quedó como entrada de bitácora aparte). De esa lista, el detector de
"ola de canales" es la señal de mayor precisión para el objetivo pedido —
más confiable que la ráfaga simple (`_check_message_burst`, que un humano
tecleando rápido en un solo canal puede llegar a disparar) o la detección
de duplicados exactos (`_check_duplicate_content`, que exige el mismo hash
de contenido y no pesca un scam con texto ligeramente distinto por canal).

### Diseño

**Regla nueva:** si el mismo usuario escribe en **3 o más canales
distintos en una ventana de 30 segundos**, se suma un puntaje alto
(70 por defecto) que por sí solo cruza `automod_threshold_timeout` (61) —
casi ningún humano escribe en 3+ canales en medio minuto, así que es una
señal de alta confianza que puede actuar sola sin depender de que el
contenido también dispare otras reglas.

Reutiliza el historial que ya mantiene `USER_HISTORY[user_id]` (deque de
`(timestamp, content_hash, channel_id)`, usado también por
`_check_duplicate_content` y `_check_message_burst`) — no hizo falta
estructura de datos nueva.

**Efecto en cadena:** al disparar la regla, el mensaje que la cruza se
borra y el autor recibe timeout (flujo ya existente en
`cogs/moderation.py::on_message`). Como el timeout impide seguir enviando
mensajes, la ráfaga se corta ahí — los canales 4, 5, 6... de un ataque en
curso ya no reciben el spam.

**Gap cerrado de paso:** `automod_score_duplicate` y `automod_score_burst`
ya existían como columnas en `GuildConfig` con valores por defecto, pero
`/config automod_scores` no las exponía — un admin no podía ajustar
justamente las dos reglas anti-spam-bot que ya existían. Se agregaron
junto con el nuevo `channel_spray`.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `database.py` | Columna `automod_score_channel_spray` (default 70) + entrada de migración |
| `services/automod_service.py` | `_check_channel_spray()`; paso 8 nuevo en `analyze_message` (antes del análisis de imágenes, que pasa a ser el paso 9) |
| `cogs/admin.py` | `/config automod_scores` gana los parámetros `duplicate`, `burst`, `channel_spray` (los dos primeros ya existían en DB pero no eran ajustables) |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todo el proyecto → sin errores.
2. Migración probada en una DB temporal (`DATABASE_PATH` apuntando a un
   sqlite nuevo): `init_db()` + `get_or_create_guild_config()` →
   `automod_score_channel_spray == 70`. Confirma que la migración aplica
   bien tanto en DB nueva como en una ya existente (mismo mecanismo que las
   demás columnas de `automod_score_*`).
3. **Pendiente:** probar en un servidor de prueba real — un usuario (o
   cuenta de prueba con permisos) escribiendo en 3 canales distintos en
   menos de 30s debe recibir timeout inmediato con la regla "Ola de
   canales" en el reporte de `_report_automod`; confirmar que un usuario
   normal conversando rápido en un solo canal **no** la dispara.

### Pendiente (siguiente en la lista de prioridad)

Los otros puntos de alta prioridad identificados en el análisis de OCR
(cobertura de imágenes pegadas como link/embed, límite de tamaño antes de
descargar, evitar el doble-OCR por excepción de idioma) siguen pendientes
para una próxima sesión.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle.

---

## 2026-07-21 (ter) — Fix: `404 Unknown interaction` al alternar módulos en producción

### Motivo

Tras desplegar y probar el menú de módulos en el servidor real ("SERVIDOR LUNA
BOT"), el usuario alternó varios módulos seguidos (`admin`, `welcome`,
`roles`, `eve_online`, `autorole`, `lunagg`, `donate`, `social`) y el bot
empezó a tirar en logs, cada vez que se elegía un módulo en el Select:

```
ERROR:discord.ui.view:Ignoring exception in view <ModuleToggleView...>
discord.errors.NotFound: 404 Not Found (error code: 10062): Unknown interaction
```

### Causa

`ModuleToggleSelect.callback` (`cogs/admin.py`) hacía `await
sync_guild_commands(...)` **antes** de responder a la interacción con
`interaction.response.edit_message(...)`. Discord exige reconocer una
interacción dentro de ~3 segundos o el token queda inválido.
`sync_guild_commands` hace un PUT bulk-overwrite de comandos por guild, que
Discord rate-limita agresivamente — los logs lo muestran en vivo:

```
WARNING:discord.http:We are being rate limited. PUT .../commands responded with 429. Retrying in 29.15 seconds.
```

Al alternar varios módulos seguidos en el mismo guild, cada sync disparaba
ese 429 y tardaba ~30s en reintentar. Para cuando el código llegaba a
`interaction.response.edit_message(...)`, el token ya había expirado →
`404 Unknown interaction`. El toggle en la base de datos sí se aplicaba
(`toggle_guild_module` corre antes y no depende de la interacción), solo
fallaba la confirmación visual en Discord.

Este patrón (sync antes de responder) es el mismo que ya evitaban
`togglemodulo_slash` y el `/config module` original con
`interaction.response.defer(ephemeral=True)` + `followup.send(...)` — pero
`ModuleToggleSelect`, al ser un componente (`discord.ui.Select`) y no un
slash command directo, no lo tenía.

### Fix

En `ModuleToggleSelect.callback`: `await interaction.response.defer()`
**antes** de `sync_guild_commands` (en una interacción de componente esto
hace un `deferred_message_update`, sin mostrar "pensando…"), y reemplazar
`interaction.response.edit_message(...)` por
`interaction.edit_original_response(...)` — este usa el token de followup
(válido ~15 min) en vez de la ventana de 3s de la respuesta inicial, así
que aguanta el retraso del rate limit sin invalidarse.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/admin.py` | `ModuleToggleSelect.callback`: `defer()` antes del sync; `edit_original_response()` en vez de `response.edit_message()` |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile cogs/admin.py` → sin errores.
2. **Pendiente:** repetir en el servidor real la misma secuencia de toggles
   rápidos que causó el error y confirmar que ya no aparece `Unknown
   interaction` en `journalctl -u lunabot`, incluso cuando Discord aplica
   el 429 al sync.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle (el bug se
detectó en el propio despliegue de la entrada anterior de esta bitácora).

---

## 2026-07-21 (bis) — Fix `@@everyone` en menciones de rol + asistente de módulos al invitar

### Motivo

Dos pedidos seguidos del usuario en la misma sesión:

1. Reportó que `/config role` → "Rol alertas sociales" → `@everyone` mostraba
   `Rol actualizado: Rol alertas sociales → @@everyone` (doble `@`) en vez de
   `@everyone`.
2. Quiere que cada servidor pueda elegir qué módulos dejar activos al invitar
   al bot (hoy todos vienen encendidos por defecto), con un constructor/menú
   en vez de tener que escribir el nombre del módulo.

### 1. Bug — `@@everyone` al mencionar el rol por defecto del servidor

**Causa:** `discord.Role.mention` (en la versión de discord.py instalada,
`role.py:408-410`) devuelve `<@&{id}>` para **cualquier** rol, sin
distinguir el rol `@everyone`. La API de Discord guarda el `name` de ese rol
literalmente como el string `"@everyone"` (a diferencia de cualquier rol
normal). El cliente de Discord renderiza una mención de rol como
`"@" + role.name`; para el rol por defecto eso da `"@" + "@everyone"` =
`@@everyone`. No es un bug de nuestro código en sí — es una particularidad
de cómo Discord representa ese rol específico — pero cualquier código que
haga `role.mention` o `<@&{id}>` a mano lo hereda si el admin llega a
configurar `@everyone` en un slot de rol.

**Fix:** nuevo helper en `utils/helpers.py`:

```python
def safe_role_mention(guild_id: int, role_id: int) -> str:
    if role_id == guild_id:
        return "@everyone"
    return f"<@&{role_id}>"
```

(el id del rol `@everyone` siempre es igual al id del guild). Aplicado en
todo lugar donde se renderiza un rol configurable que podría terminar siendo
`@everyone`:

| Archivo | Dónde |
|---------|-------|
| `cogs/admin.py` | `/config show` (`fmt_role`), `/config role` (confirmación + log) |
| `cogs/social.py` | `/social status`, y el mensaje real de alerta en `_announce_if_new` (el más importante: si el rol social queda en `@everyone`, cada alerta publicada salía doblada) |
| `cogs/autorole.py` | `/autorole view` |
| `services/autorole_service.py` | Confirmación de `/autorole set` y log al asignar el rol a un miembro nuevo |

`autorole_service.py` ya rechazaba `@everyone` explícitamente en
`set_auto_role()` (`role.is_default()`), así que ahí el cambio es solo
blindaje por consistencia, no corrige un bug activo.

### 2. Asistente de módulos al invitar (sin backend nuevo)

**Objetivo del usuario:** un "constructor" donde, al invitar el bot, se
elija qué módulos activar en vez de que todos vengan encendidos sin más.

**Decisión de arquitectura (con el usuario, vía pregunta directa):** existían
dos caminos —

- **A) Selector en la web + callback OAuth2 (`state` + `redirect_uri`)** —
  técnicamente lo que se pidió literalmente, pero exige levantar un endpoint
  HTTP público (dominio + HTTPS) para recibir el redirect de Discord, ya que
  hoy la landing (`documentacion/landing/plantilla.html`) es HTML estático
  puro sin backend.
- **B) Menú nativo en Discord al entrar** — cero infraestructura nueva:
  reutilizar el mismo `discord.ui.Select` de `/config module` como mensaje
  de bienvenida al unirse.

Se eligió **B**.

**Cambios:**

| Pieza | Detalle |
|-------|---------|
| `cogs/admin.py` → `load_modules()` | Función libre (antes método `Admin._load_modules`) para leer `modules.json` sin depender de una instancia del cog. `Admin._load_modules` ahora delega en ella. |
| `cogs/admin.py` → `ModuleToggleSelect` / `ModuleToggleView` | Ya no toman un `admin_cog`, toman `bot` + `guild_id` directamente. Todo se resuelve contra `self.guild_id` (nunca `interaction.guild`), porque el menú ahora puede llegar **por DM**, donde no hay guild en la interacción. `ModuleToggleView` acepta `timeout` (900s por defecto para el asistente; `/config module` sigue pasando 180s). |
| `cogs/admin.py` → `ModuleToggleSelect._can_manage()` | Nuevo: verifica `administrator` contra el guild real (`guild.get_member`/`fetch_member`), no contra `interaction.user.guild_permissions` — necesario porque, a diferencia de `/config module` (ya protegido por el check del slash command), este mismo Select también puede llegar como mensaje normal a un canal (fallback sin DM), sin esa protección automática. |
| `main.py` → `_find_inviter()` | Busca en el audit log (`discord.AuditLogAction.bot_add`) quién invitó al bot, para poder mandarle el asistente por DM. Requiere `view_audit_log`; sin permiso o sin entrada, devuelve `None`. |
| `main.py` → `send_module_setup_wizard()` | Manda el `ModuleToggleView` (todos los módulos ✅ por defecto) por DM a quien invitó si se identifica; si falla (DMs cerrados, sin audit log) cae al `system_channel` del guild o al primer canal de texto donde el bot pueda escribir. |
| `main.py` → `on_guild_join` | Ahora llama a `send_module_setup_wizard(guild)` después de `sync_guild_commands`. |

**Por qué no se implementó la opción A:** requeriría dominio propio con
HTTPS para el `redirect_uri` de Discord y un servicio adicional (aunque
podría vivir embebido en el propio proceso del bot vía `aiohttp`). Queda
documentado como posible mejora futura si el proyecto llega a tener
infraestructura web propia.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `utils/helpers.py` | `safe_role_mention()` |
| `cogs/admin.py` | `safe_role_mention` en `/config show`/`/config role`; `load_modules()` libre; `ModuleToggleSelect`/`ModuleToggleView` desacoplados de `Admin`; `_can_manage()` |
| `cogs/social.py` | `safe_role_mention` en `/social status` y `_announce_if_new` |
| `cogs/autorole.py` | `safe_role_mention` en `/autorole view` |
| `services/autorole_service.py` | `safe_role_mention` en confirmaciones y log de asignación |
| `main.py` | `_find_inviter()`, `send_module_setup_wizard()`, `on_guild_join` actualizado |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todos los `.py` tocados → sin errores.
2. `python -c "import main"` con el venv del proyecto → import limpio, sin
   ciclos (confirma que `cogs.admin.ModuleToggleView` es importable desde
   `main.py` sin cargar el cog `Admin` como extensión).
3. **Pendiente (recomendado antes de deploy):** probar en un servidor de
   prueba real — `/config role` apuntando a `@everyone` debe mostrar
   `@everyone` (una sola vez); invitar el bot a un guild nuevo debe generar
   el DM (o el mensaje en canal si el DM falla) con el menú de módulos, y
   alternar módulos desde ahí debe rechazar a quien no sea admin del guild.

### Estado

Implementado en rama `server-oracle` (working tree), pendiente de
commit/deploy.

---

## 2026-07-21 — UX de `/config`: filtrado por módulo activo, menú de módulos, `/timestamp` efímero

### Motivo

Feedback directo del usuario sobre el bot en uso real:

1. `/config channel` ofrecía tipos de canal de módulos desactivados (ej. `killmails`
   con `eve_online` apagado) — no tenía sentido pedir un canal que ningún módulo
   activo iba a usar.
2. `/config role` no permitía configurar el **rol de alertas sociales**
   (`GuildConfig.social_role`), a pesar de que la columna ya existía y `/config show`
   ya la mostraba. Esa función vivía duplicada en `/social channel set`, generando
   dos caminos para lo mismo.
3. `/config module` pedía el nombre del módulo como texto libre: fácil de escribir
   mal, sin pista de qué módulos existen.
4. `/timestamp` respondía en público — el resultado (el código `<t:…:…>`) solo lo
   necesita quien lo pidió; la respuesta visible generaba ruido de comandos en el canal.

### 1. `/config channel` y `/config role` — solo tipos de módulos activos

**Problema técnico:** `channel_type`/`role_type` usaban `@app_commands.choices(...)`,
una lista **estática** fijada al registrar el comando. Discord no permite que esa
lista cambie según el servidor que la consulta, así que no se podía "ocultar"
`killmails` solo en guilds con `eve_online` apagado usando choices.

**Fix:** se reemplazó `choices` por un parámetro `str` + `@<comando>.autocomplete(...)`
(mismo patrón ya usado en `togglemodulo`/`recargar`), que sí puede evaluar el guild
de la interacción en cada tecleo.

| Pieza nueva | Qué hace |
|-------------|----------|
| `CHANNEL_TYPE_CONFIG` / `ROLE_TYPE_CONFIG` (dicts en `cogs/admin.py`) | Por tipo: `label`, columna de `GuildConfig`, y el `module` del que depende (`None` = siempre disponible) |
| `Admin._module_active(guild_id, module_name)` | Habilitado globalmente en `modules.json` **y** activado en ese guild. Reemplaza el closure `is_active` que antes solo vivía dentro de `config_show` |
| `config_channel_autocomplete` / `config_role_autocomplete` | Filtran las sugerencias con `_module_active`; el comando valida el mismo mapa antes de escribir en la DB (rechaza valores tecleados a mano que no correspondan) |

Mapeo aplicado:

| Canal | Módulo | Rol | Módulo |
|-------|--------|-----|--------|
| `welcome` | `welcome` | `verified` / `not_verified` / `new_account` | `moderation` |
| `mod_logs` / `verification` | `moderation` | `inactive` | `roles` |
| `killmails` | `eve_online` | `auto_assign` | `autorole` |
| `social` | `social` | `social` | `social` |
| `config_logs` / `admin_logs` / `announcements` | *(siempre disponibles)* | — | — |

`announcements` se dejó sin módulo asociado a propósito: lo usa tanto
`eve_online` (noticias) como `/broadcast` del owner (`cogs/owner.py`), que no
depende de ningún módulo activable — gatearlo por `eve_online` habría roto esa
segunda función.

### 2. Rol de alertas sociales centralizado en `/config role` + `/config channel`

- `/config role` ahora incluye el choice **"Rol alertas sociales"** → columna
  `social_role` (vía autocomplete, sujeto al filtro de módulo `social`).
- `/config channel` ya tenía el tipo `social` → `social_channel`.
- Con ambos cubiertos por `/config`, se **eliminaron `/social channel set` y
  `/social channel view`** de `cogs/social.py` (junto con el grupo `channel` que
  los contenía) para no tener dos caminos configurando lo mismo. `/social` queda
  enfocado solo en la watchlist: `media add|remove|list` + `status` (lectura).

### 3. `/config module` — menú desplegable en vez de texto libre

Se quitaron los parámetros `module_name` (texto) y `action` (choices) del
comando. Ahora `/config module` (sin argumentos) abre un `discord.ui.Select`
con todos los módulos habilitados globalmente en `modules.json`, marcados
✅/❌ según su estado en ese servidor. Elegir un módulo lo alterna al instante,
llama a `sync_guild_commands` y refresca el propio menú para seguir alternando
otros módulos sin reabrir el comando.

| Pieza nueva | Detalle |
|-------------|---------|
| `ModuleToggleSelect` (`cogs/admin.py`) | Reutiliza el patrón de `ChannelTypeSelect`/`ChannelSelect`, ya presente en el archivo pero sin conectar a ningún comando hasta ahora |
| `ModuleToggleView` | `timeout=180`, igual que `ChannelSelectView` |
| `config_module` | Sin parámetros; valida que existan módulos globalmente activos antes de mostrar el menú |

`/togglemodulo` (comando de una sola línea, con autocomplete) no se tocó —
sigue siendo la vía rápida por texto para quien la prefiera.

### 4. `/timestamp` — respuesta efímera

Una línea en `cogs/timestamps.py`: `send_message(embed=embed)` →
`send_message(embed=embed, ephemeral=True)`. Solo quien ejecuta el comando ve
el timestamp generado; evita ensuciar el canal con resultados que nadie más
necesita ver.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/admin.py` | `CHANNEL_TYPE_CONFIG`, `ROLE_TYPE_CONFIG`, `_module_active`, autocompletados de `config_channel`/`config_role`, `ModuleToggleSelect`/`ModuleToggleView`, `config_module` reescrito, `config_show` reutiliza `_module_active` |
| `cogs/social.py` | Eliminado grupo `channel` (`channel_set`, `channel_view`) |
| `cogs/timestamps.py` | `/timestamp` con `ephemeral=True` |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile cogs/admin.py cogs/social.py cogs/timestamps.py` → sin errores.
2. Revisión manual: sin referencias colgantes a `/social channel` ni a los
   `Choice` estáticos eliminados (`grep` sobre el repo).
3. **Pendiente (recomendado antes de deploy):** probar en un servidor real —
   `/config channel` y `/config role` con `eve_online` apagado (no debe sugerir
   `killmails` ni verse afectado el resto); `/config module` alternando dos o
   tres módulos seguidos desde el mismo menú; `/timestamp` confirmando que solo
   el autor ve la respuesta.

### Estado

Implementado en rama `server-oracle` (cambios en working tree), pendiente de
commit/deploy.

---

## 2026-07-20 — Auditoría de código: caché autorole, sync por guild, APIs sociales

### Motivo

Revisión sistemática del código real (`cogs/social.py`, `cogs/owner.py`, arquitectura
de sincronización por servidor y capa de acceso a datos), con verificación ejecutada
(compilación, carga de módulos, regex, tipos de excepción). Se corrigieron seis
hallazgos concretos; el resto de la auditoría confirmó que no hay problemas en
comandos duplicados, `check_module_enabled` en DMs, ni el fix previo de
`youtube_rss.py`.

### Resumen de carga (verificado al aplicar)

| Comprobación | Resultado |
|--------------|-----------|
| Archivos `.py` compilan | Sin errores de sintaxis |
| Módulos activos en `modules.json` + `cogs.owner` | 11 + owner = 12 extensiones |
| Comandos hoja duplicados | 0 (con `eve_online` desactivado: 62 endpoints) |
| `cogs/owner.py` | Cargado directo en `main.py`, fuera de `modules.json` |

---

### 1. Bug — `/config show` mostraba autorole desactualizado (caché)

**Causa:** dos caminos distintos para `GuildConfig`:

- `database.py` → `get_or_create_guild_config()` (con `@lru_cache`) /
  `update_guild_config()` (limpia caché al escribir) — usado por casi todo el bot.
- `repositories/guild_settings_repository.py` → escribía directo a SQLite **sin**
  limpiar el caché — usado solo por `autorole_service.py`.

**Reproducible:** `/config show` (llena caché) → `/autorole set` o `/autorole disable`
(vía repositorio) → `/config show` seguía mostrando el rol viejo.

**Fix aplicado (opción b — consolidar en una sola ruta):**

| Antes | Después |
|-------|---------|
| `GuildSettingsRepository.get_config` / `update_role` / `remove_role` | `get_or_create_guild_config` + `update_guild_config` |
| Archivo `repositories/guild_settings_repository.py` | **Eliminado** |
| Escrituras de autorole sin invalidar caché | `update_guild_config` llama a `cache_clear()` |

**Archivos:** `services/autorole_service.py`, eliminado `repositories/guild_settings_repository.py`,
`documentacion/desarrollo/arquitectura.md` (sin carpeta `repositories/`).

---

### 2. Rate limit — `sync_guild_commands` en `on_ready` sin pausa

**Problema:** el bucle `for guild in bot.guilds: await sync_guild_commands(...)` hacía
una llamada HTTP por servidor sin espera; con decenas de guilds, Discord responde
`429` y algunos servidores quedan sin sync (el handler atrapa el error por guild,
pero en silencio).

**Fix:** `await asyncio.sleep(1)` entre servidores (índice > 0), en:

- `main.py` → `on_ready()`
- `cogs/admin.py` → `/recargar` (rama que re-sincroniza todos los guilds tras
  `clear_global_commands`)

---

### 3. Errores de red — clientes Twitch y Kick

**Problema:** `utils/twitch_api.py` y `utils/kick_api.py` no envolvían las llamadas
`aiohttp` con manejo de conectividad. Un timeout o DNS caído se propagaba crudo;
`@poll_streams.error` evitaba matar el loop, pero generaba ruido en logs y reinicios
innecesarios.

**Fix:** mismo patrón que `youtube_rss.py`:

```python
except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
    logger.warning("… error de red: %s", exc)
    raise TwitchAPIError(...) from exc  # o KickAPIError
```

**Funciones tocadas:**

| Archivo | Funciones |
|---------|-----------|
| `utils/twitch_api.py` | `_ensure_token`, `resolve_user`, `get_streams_by_user_ids` |
| `utils/kick_api.py` | `_ensure_token`, `resolve_channel`, `get_livestreams_by_user_ids` (+ fallback `/channels`) |

Los errores de negocio (`TwitchAPIError` / `KickAPIError` por HTTP 4xx/5xx) siguen
propagándose igual; solo la capa de red se traduce a warning + excepción tipada.

---

### 4. Integridad — índice único en `GuildModule`

**Problema:** sin `UNIQUE(guild_id, module_name)`, dos toggles simultáneos podían
insertar filas duplicadas; `is_module_enabled()` y `toggle_guild_module()` usan
`.first()` → estado impredecible.

**Fix:**

| Pieza | Cambio |
|-------|--------|
| Modelo `GuildModule` | `__table_args__ = (UniqueConstraint("guild_id", "module_name", name="uq_guild_module"),)` |
| `toggle_guild_module()` | `try/except IntegrityError` en INSERT: rollback → SELECT → UPDATE |
| `init_db()` | Deduplica filas existentes + `CREATE UNIQUE INDEX IF NOT EXISTS uq_guild_module` |

`create_all()` no añade constraints a tablas ya creadas; la migración en `init_db()`
cubre bases de datos en producción.

---

### 5. UX — `/togglemodulo` y `/config module` con módulo globalmente off

**Problema:** si `"enabled": false` en `modules.json`, el cog no está en memoria pero
`/togglemodulo` escribía en `guild_modules` y respondía éxito falso.

**Fix:** antes de `toggle_guild_module`, comprobar `modules[normalized]["enabled"]`.
Si es `False`, mensaje ephemeral:

> Este módulo está deshabilitado globalmente en `modules.json`; actívalo ahí y
> reinicia el bot antes de habilitarlo por servidor.

Aplicado en `togglemodulo_slash` y `config_module` (`cogs/admin.py`).

---

### Confirmaciones — sin cambio (auditoría)

- Cero comandos duplicados al cargar extensiones activas + `cogs.owner`.
- `check_module_enabled` maneja `interaction.guild is None` (DMs).
- Fix previo de `youtube_rss.py` (regex RSS, feed vacío, `TimeoutError`) intacto.
- Nombres repetidos `_headers` / `__init__` entre clientes API: patrón esperado, no redundancia.

---

### Archivos tocados (esta sesión)

| Archivo | Cambio |
|---------|--------|
| `services/autorole_service.py` | Una sola ruta vía `database.py`; invalida caché al escribir |
| `repositories/guild_settings_repository.py` | Eliminado |
| `repositories/__init__.py` | Eliminado (paquete vacío) |
| `database.py` | `UniqueConstraint` + `IntegrityError` + migración índice único |
| `main.py` | Pausa 1 s entre sync por guild en `on_ready` |
| `cogs/admin.py` | Aviso módulo global off; pausa en `/recargar` multi-guild |
| `utils/twitch_api.py` | Manejo `ClientError` + `TimeoutError` |
| `utils/kick_api.py` | Idem |
| `documentacion/desarrollo/arquitectura.md` | Sin `repositories/`; APIs sociales en `utils/` |
| `documentacion/historial/bitacora.md` | Esta entrada |

---

### Verificación post-cambio

1. `python -m py_compile` sobre todos los `.py` → OK.
2. Carga de 11 módulos activos + `cogs.owner` → 62 comandos hoja, 0 duplicados
   (`eve_online` desactivado en `modules.json`).
3. Caché: `get_or_create_guild_config(…)` → `update_guild_config(…, role_auto_assign=…)`
   → `cache_info().currsize == 0`.
4. Flujo manual recomendado en Discord:
   - `/config show` → `/autorole set @Rol` → `/config show` debe mostrar el rol nuevo.
   - `/togglemodulo eve_online` con módulo off en JSON → mensaje de aviso, sin escribir DB.
5. Tras deploy: reiniciar bot; revisar logs de `on_ready` (sync por guild con pausa).

### Estado

Implementado en rama `server-oracle` (cambios en working tree, pendiente commit/deploy).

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

## 2026-07-16 — `/broadcast`: anuncios del dueño a todos los servidores

### Contexto

Idea #6 de `ideas/analisis-ideas.txt` (“Anuncios a todos los servidores”).
Útil solo como herramienta del dueño del bot (mantenimiento, changelog), no
como módulo público: si cualquier admin pudiera spamear N servidores, Discord
y la reputación del bot lo pagarían.

### Requisitos acordados

- Solo el dueño puede **ver** y **usar** el comando.
- Al ejecutarlo, el bot envía el mensaje al canal de **anuncios** ya configurado
  por cada guild (`GuildConfig.announcements_channel`, vía `/config channel` →
  announcements).
- Respetar rate limits (pausa entre guilds).
- Resumen de a cuántos llegó / falló u omitió.

### Por qué no basta `administrator`

`@app_commands.checks.has_permissions(administrator=True)` lo pasaría **cualquier
admin de cualquier servidor**. La restricción real es comparar
`interaction.user.id` con `OWNER_ID` / `OWNER_IDS` del `.env`.

Además, para que el comando **no aparezca** en el autocompletado de otros
servidores, no se sincroniza en esos guilds: solo en `OWNER_GUILD_ID`.

### Diseño implementado

| Pieza | Detalle |
|-------|---------|
| Cog | `cogs/owner.py` — **no** va en `modules.json`; `main.py` lo carga siempre |
| Comando | `/broadcast mensaje:<texto>` |
| Visibilidad | `utils/command_sync.py` → `OWNER_ONLY_COMMANDS = ("broadcast",)`; se quita de todos los guilds excepto `OWNER_GUILD_ID` |
| Permiso real | `@app_commands.check(is_bot_owner)` en `utils/checks.py` |
| Config | `OWNER_ID`, `OWNER_GUILD_ID` (opcional `OWNER_IDS`) en `config.py` / `.env` |
| Confirmación | Vista con botones “Enviar a todos” / “Cancelar” (evita disparos accidentales) |
| Envío | Recorre `bot.guilds`; lee `announcements_channel`; `asyncio.sleep(1.2)` entre guilds |
| Feedback | Followup ephemeral: OK vs fallos/omitidos (sin canal, canal inválido, sin permiso, etc.) |

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/owner.py` | Nuevo: `/broadcast` + confirmación + loop de envío |
| `main.py` | `load_extension("cogs.owner")` tras los módulos de `modules.json` |
| `config.py` | `OWNER_IDS`, `OWNER_GUILD_ID` |
| `utils/checks.py` | `is_bot_owner` |
| `utils/command_sync.py` | Filtrado owner-only al sync por guild |
| `proyecto-luna/.env` | Placeholders `OWNER_ID` / `OWNER_GUILD_ID` |
| `contexto/contexto-proyecto.txt` | Notas para agentes Cursor |

### Cómo activarlo en producción

1. Rellenar en `.env`:
   - `OWNER_ID` = Discord user ID del dueño (Modo desarrollador → Copiar ID).
   - `OWNER_GUILD_ID` = ID del servidor donde el dueño verá `/broadcast`.
2. Reiniciar el bot (systemd: `sudo systemctl restart lunabot`).
3. En ese servidor: `/broadcast mensaje:...` → confirmar.
4. Cada guild destino debe tener canal de anuncios configurado; si no, se omite.

### Verificación

1. En un guild **distinto** de `OWNER_GUILD_ID`, `/broadcast` **no** debe salir en `/`.
2. En el guild dueño, solo el user de `OWNER_ID` puede confirmar/usar; otro usuario falla el check.
3. Guilds con `announcements_channel` reciben el texto; el resto aparecen en “Fallos/omitidos”.
4. El resumen ephemeral muestra conteos coherentes.

### Estado

Implementado en código local (pendiente de commit/deploy a Oracle si aplica).
No es un módulo toggleable por servidor: es herramienta del dueño.

---

## 2026-07-16 — Plan: módulo de anuncios de redes (Twitch / YouTube) — sin código aún

### Contexto

Idea #1 de `ideas/analisis-ideas.txt` (“Anuncios de redes”). Prioridad media;
vale la pena si hay streamers/creadores en la comunidad. En esta sesión se
**planificó** la integración; **no se escribió código** del módulo.

Encaja con patrones ya existentes:

- Watchlist por guild → como zKill (`ZkillWatchlist`).
- Tarea periódica → canal configurado → como `events_eve` (RSS EVE).
- Mejora respecto a `events_eve`: deduplicar en **SQLite** (hoy `seen_links` solo
  está en memoria y se pierde al reiniciar).

### Objetivo

Cada servidor elige qué cuentas Twitch/YouTube vigilar y en qué canal avisar.
El bot detecta “en vivo” / “vídeo nuevo” y publica un embed, sin spam duplicado.

### Encaje en la arquitectura Luna

| Pieza | Propuesta |
|-------|-----------|
| Módulo | `social` (o `stream_alerts`) en `modules.json` + cog propio |
| On/off por guild | `/togglemodulo` / `guild_modules` como el resto |
| Watchlist | Tabla de suscripciones por `guild_id` + plataforma |
| Destino | Canal propio `social_channel` en `GuildConfig` (no reutilizar `announcements`: ya lo usan EVE y `/broadcast`) |
| Dedupe | Tabla `SocialSeen` en `bot.db` |
| Helpers | `utils/twitch_api.py`, RSS/YouTube en utils |

No meterlo dentro de `eve_online` ni de `admin`: es comunidad/entretenimiento, opcional.

### Modelos de datos previstos

**`SocialSubscription`**

- `guild_id`, `platform` (`twitch` \| `youtube`), `external_id`, `display_name`
- Unique: `(guild_id, platform, external_id)`
- Twitch: guardar `user_id` Helix (estable), no solo el nick.
- YouTube: guardar channel ID (`UC…`).

**`SocialSeen`**

- Preferible por guild: unique `(guild_id, platform, event_id)`
- Ejemplos de `event_id`: `stream:<stream_id>`, `video:<videoId>`

**`GuildConfig`**

- Nueva columna `social_channel` (BigInteger)

Opcional más adelante: mensaje custom, rol a mencionar, filtros “solo live / solo VOD”.

### Comandos previstos (slash)

Grupo `/social` (admin del servidor):

- `/social channel set|view`
- `/social twitch add|remove|list`
- `/social youtube add|remove|list`
- `/social status` (módulo + canal + nº de suscripciones)

### Twitch — dos fases

| Fase | Enfoque | Notas |
|------|---------|--------|
| **A (inicio)** | Polling Helix cada 2–3 min | `TWITCH_CLIENT_ID` + `TWITCH_CLIENT_SECRET` → token app; `GET /streams?user_id=…` en batch; anunciar solo si el `stream_id` es nuevo en `SocialSeen` |
| **B (después)** | EventSub `stream.online` | Requiere URL HTTPS pública; más instantáneo; polling como fallback |

Para Luna en Oracle: **empezar por A**. EventSub cuando el hosting 24/7 y la red estén estables.

### YouTube — RSS primero

- Feed: `https://www.youtube.com/feeds/videos.xml?channel_id=UC…`
- Loop cada **5–10 min** (más lento que Twitch).
- Deduplicar por `yt:videoId` en `SocialSeen`.
- Sin API key al inicio. Data API v3 solo si hace falta resolver `@handle` o filtros avanzados.

### Flujo runtime previsto

```
cada N minutos (o webhook Twitch en fase B)
  → unión de IDs a vigilar (todos los guilds)
  → consulta Twitch / RSS YouTube
  → eventos nuevos
  → por cada guild suscrito a ese creator:
        si módulo social ON + social_channel OK + no visto
          → embed → guardar SocialSeen
  → respetar rate limit / sleep
```

Un solo loop global (como zKill), no un loop por guild. Filtrar con
`is_module_enabled(guild_id, "social")`.

### Embeds mínimos

- **Twitch:** título, juego, URL `twitch.tv/…`, thumbnail, “En vivo”.
- **YouTube:** título, URL del vídeo, thumbnail, nombre del canal.

### Fases de implementación (cuando se codee)

| Fase | Qué | Esfuerzo orientativo |
|------|-----|----------------------|
| 0 | Cerrar decisiones (abajo) | — |
| 1 | DB + `/social channel` + entrada en `modules.json` / `MODULE_EXTENSIONS` / `command_sync` | ~½ día |
| 2 | Twitch polling + add/remove/list + embeds | ~1–1.5 días |
| 3 | YouTube RSS + mismos comandos | ~½–1 día |
| 4 | Límites por guild, logs, pruebas multi-servidor | ~½ día |
| 5 | EventSub Twitch (opcional) | ~1–2 días extra |

Recomendación de producto: **Twitch primero**; YouTube enseguida si hay creadores de VOD.

### Riesgos y reglas

- Cuotas Twitch: batch de user_ids; intervalo ≥ 2 min; no un request por canal.
- Spam al reiniciar: `SocialSeen` en DB (no copiar el patrón solo-memoria de `events_eve`).
- Falsos positivos: solo transición a “online” (nuevo `stream_id`), no cada poll.
- Secretos en `.env`, nunca en git.
- Límite sugerido: máx. N suscripciones por guild (ej. 5 Twitch + 5 YouTube).
- Módulo apagado → no enviar aunque queden filas en la watchlist.

### Decisiones pendientes antes de codear

1. ¿Canal propio `social_channel` o reutilizar `announcements`? → **recomendado: propio**.
2. ¿v1 solo Twitch o Twitch + YouTube juntos?
3. ¿Mencionar un rol al anunciar? (sí / no / después).
4. ¿Máximo de suscripciones por servidor?

### Estado

**Solo plan documentado en su momento.** Implementación completada el
2026-07-17 — ver entrada siguiente en esta bitácora.
Fuente de producto: `ideas/analisis-ideas.txt` §1.

---

## 2026-07-17 — Módulo `social` implementado (Twitch / YouTube / Kick)

### Contexto

Continuación del plan del 2026-07-16 (entrada anterior en esta bitácora).
En la sesión previa se había empezado la infraestructura (DB / config /
`modules.json` / admin parcial) y se cortó la conversación. Esta sesión
**completó e implementó** el módulo: helpers de API, cog con comandos slash,
polling global, dedupe en SQLite y registro de credenciales.

Fuente de producto: `ideas/analisis-ideas.txt` §1 (“Anuncios de redes”).
Encaje: watchlist por guild (como zKill) + tarea periódica → canal (como
`events_eve`), con dedupe persistente (mejora respecto a `seen_links` en memoria).

### Decisiones cerradas (antes pendientes)

| Tema | Decisión |
|------|----------|
| Canal destino | Propio: `GuildConfig.social_channel` (no reutilizar `announcements`) |
| Plataformas v1 | Twitch + YouTube + **Kick** juntos |
| Mención de rol | Después (no en v1) |
| Límite | 5 suscripciones **por plataforma** y por guild (`SOCIAL_MAX_PER_PLATFORM = 5`) |
| Watchlist | SQLite por guild vía `/social … add`; **nunca** nicks/URLs de creadores en `.env` |
| `.env` | Solo Client ID/Secret (o API key) de las **apps del bot** |
| Twitch fase A/B | Solo polling Helix (fase A). EventSub queda pendiente |
| YouTube | RSS primero; Data API v3 opcional solo para resolver `@handle` |

### Inventario de archivos tocados

#### Archivos nuevos

| Archivo | Rol |
|---------|-----|
| `proyecto-luna/cogs/social.py` | Cog `Social` (GroupCog): comandos + loops de polling + embeds |
| `proyecto-luna/utils/twitch_api.py` | App token Helix, resolver login, `GET /streams` en batch |
| `proyecto-luna/utils/youtube_rss.py` | RSS Atom del canal, scrape/`@handle`, seed de video IDs |
| `proyecto-luna/utils/kick_api.py` | App token Kick, resolver slug, livestreams por user id |

#### Archivos modificados

| Archivo | Cambio |
|---------|--------|
| `proyecto-luna/database.py` | Columna `GuildConfig.social_channel`; modelos `SocialSubscription`, `SocialSeen`; helpers CRUD + `is_social_seen` / `mark_social_seen`; migración `ALTER TABLE` para `social_channel`; constante `SOCIAL_MAX_PER_PLATFORM` |
| `proyecto-luna/config.py` | `TWITCH_CLIENT_ID/SECRET`, `KICK_CLIENT_ID/SECRET`, `YOUTUBE_API_KEY` (opcional); `MODULE_EXTENSIONS["social"] = "cogs.social"` |
| `proyecto-luna/modules.json` | Entrada `"social": { "enabled": true, "category": "entretenimiento" }` |
| `proyecto-luna/utils/command_sync.py` | `MODULE_COG_NAMES["social"] = ["Social"]`; fix GroupCog: al desactivar módulo también se quita `cog.app_command` (antes `get_app_commands()` devolvía `[]` y `/social` seguía visible) |
| `proyecto-luna/cogs/admin.py` | Select UI + `/config channel` choice + key_map + `/config show` field para `social` → `social_channel` |
| `proyecto-luna/.env` | Placeholders de keys sociales (no commitear este archivo) |
| `documentacion/historial/bitacora.md` | Esta entrada |

No se tocó `main.py`: el módulo se carga solo vía `modules.json` + `MODULE_EXTENSIONS`.

### Modelos de datos (SQLite / `bot.db`)

**`GuildConfig.social_channel`** (`BIGINT`, nullable)
Canal de Discord donde se publican las alertas de este guild.

**`social_subscriptions`** (`SocialSubscription`)

| Columna | Uso |
|---------|-----|
| `guild_id` | Servidor dueño de la suscripción |
| `platform` | `twitch` \| `youtube` \| `kick` |
| `external_id` | ID estable (Helix user_id, `UC…`, Kick broadcaster_user_id) |
| `display_name` | Nombre para mostrar en listados |
| `login_or_slug` | Nick/slug para URLs de embeds |
| Unique | `(guild_id, platform, external_id)` |

**`social_seen`** (`SocialSeen`)

| Columna | Uso |
|---------|-----|
| `guild_id`, `platform`, `event_id` | Dedupe por servidor |
| `seen_at` | Timestamp |
| Unique | `(guild_id, platform, event_id)` |

Ejemplos de `event_id`:
- Twitch: `stream:<stream_id>`
- YouTube: `video:<videoId>`
- Kick: `kick_stream:<id>` (uuid o `user_id:start_time` en fallback)

### Comandos slash (grupo `/social`)

Permisos: administrador del servidor. Check de módulo: `check_module_enabled(..., "social")`.

| Comando | Descripción |
|---------|-------------|
| `/social channel set` | Canal de alertas + rol opcional para `{rol}` |
| `/social channel view` | Muestra canal y rol |
| `/social status` | Módulo ON/OFF, canal, rol, conteos, estado de keys |
| `/social media add` | Añade canal: `plataforma` (choices) + `canal` + `mensaje` opcional |
| `/social media remove` | Quita canal por plataforma + nick/URL |
| `/social media list` | Lista (filtro opcional por plataforma) |

Alternativa de canal: `/config channel` → “Canal de redes sociales” (mismo campo DB).

Los antiguos `/social twitch|youtube|kick …` se **reemplazaron** por `/social media …`
(un solo flujo con choices de plataforma).

### Plantillas de mensaje (`custom_message`)

Columna `SocialSubscription.custom_message` (TEXT, nullable). Si es NULL → plantilla
por defecto según plataforma:

| Plataforma | Default |
|------------|---------|
| Twitch / Kick | `{rol} {nombre} está en vivo — {url}` |
| YouTube | `{rol} {nombre} subió un video nuevo — {url}` |

Variables al publicar:

| Variable | Valor |
|----------|-------|
| `{rol}` | Mención del rol de `GuildConfig.social_role` (si no hay, se omite sin hueco) |
| `{nombre}` | Nombre del creador |
| `{plataforma}` | Twitch / YouTube / Kick |
| `{url}` | Link al stream o vídeo |
| `{juego}` | Juego/categoría (Twitch/Kick); vacío en YouTube |

El parámetro `mensaje` de `/social media add` tiene **autocomplete** que sugiere
variables y plantillas por defecto (choices de Discord limitan value a 100 chars;
el texto libre del usuario puede ser más largo, hasta 500 en DB).

El aviso se envía como `content` (plantilla renderizada) + embed enriquecido.

### Runtime (polling)

Un solo loop global por plataforma (no un loop por guild), como zKill:

```
cada ~2.5 min (Twitch + Kick) / ~8 min (YouTube)
  → unión de external_ids de todos los guilds
  → consulta Helix / Kick API / RSS YouTube (batch donde aplica)
  → por cada evento nuevo y por cada guild suscrito:
        si módulo social ON + social_channel OK + event_id no en SocialSeen
          → embed → mark_social_seen
```

**Seed al añadir:** si el streamer ya está en vivo o el canal de YouTube ya tiene
vídeos, se marcan como vistos **sin anunciar**, para no spamear al suscribir.

**Spam al reiniciar:** `SocialSeen` persiste en SQLite (a diferencia de
`events_eve.seen_links` en memoria).

### Credenciales (`.env` del bot)

| Plataforma | Variables | Obligatoria | Dónde crear |
|------------|-----------|-------------|-------------|
| Twitch | `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET` | Sí para Twitch | https://dev.twitch.tv/console |
| Kick | `KICK_CLIENT_ID`, `KICK_CLIENT_SECRET` | Sí para Kick | https://kick.com/settings/developer |
| YouTube | `YOUTUBE_API_KEY` | No | Google Cloud Console (Data API v3); RSS funciona sin ella |

Importante: las **cuentas a vigilar no van en `.env`**. Cada comunidad las
añade sola con `/social … add`.

### Cómo activar / probar

1. Rellenar keys Twitch (y Kick si aplica) en `proyecto-luna/.env`.
2. Reiniciar el bot (`systemctl restart lunabot` en Oracle, o proceso local).
3. En el servidor Discord: activar módulo si hace falta (`/togglemodulo social`).
4. `/social channel set #canal-alertas [@rol]`.
5. `/social media add plataforma:YouTube canal:@lial97 mensaje:{rol} {nombre} acaba de subir…`
6. Comprobar `/social status` y `/social media list`.
7. Reiniciar el bot y verificar que **no** re-anuncia el mismo stream/vídeo.

### Pendiente opcional (no hecho)

- EventSub Twitch `stream.online` (fase B; necesita URL HTTPS pública)
- Editar plantilla de una suscripción ya existente (`/social media edit`)
- Filtros solo-live vs VOD
- Actualizar `contexto/contexto-proyecto.txt` y manual de usuario cuando se
  despliegue a producción

### Estado

Implementado en código local (archivos nuevos + diffs listados arriba),
incluyendo plantillas personalizadas y `/social media` unificado (2026-07-17).
Pendiente de commit/deploy a Oracle y de rellenar keys reales en `.env`.
Módulo `social` aparece con `enabled: true` en `modules.json`.

---

## 2026-07-17 (bis) — Plantillas personalizadas + `/social media`

### Qué cambió respecto a la entrada anterior del mismo día

| Antes | Ahora |
|-------|-------|
| `/social twitch\|youtube\|kick add\|remove\|list` | `/social media add\|remove\|list` con `plataforma` (choices) |
| Solo embed, sin texto custom | `content` desde plantilla + embed |
| Sin rol de mención | `GuildConfig.social_role` vía `/social channel set … rol:` |
| — | `SocialSubscription.custom_message` + autocomplete de variables |

### Archivos tocados en este incremento

| Archivo | Cambio |
|---------|--------|
| `database.py` | `social_role`, `custom_message`; migraciones ALTER; `add_social_subscription(..., custom_message=)` |
| `cogs/social.py` | Grupo `media`, `render_social_message`, autocomplete, announce con content |
| `cogs/admin.py` | `/config show` muestra rol de alertas sociales |
| `bitacora.md` | Esta nota |

### Ejemplo

```
/social media add plataforma:YouTube canal:https://www.youtube.com/@lial97 mensaje:{rol} {nombre} acaba de subir un video nuevo
```

---

## 2026-07-17 (ter) — YouTube: pegar link del canal (resolución fiable)

### Motivo

Quien no sabe de informática no debería tener que sacar el ID `UC…` a mano.
`/social media add` ya aceptaba URL/`@handle`, pero el scrape usaba un regex
genérico `UC…` que podía devolver IDs basura.

### Cambio

| Pieza | Qué hace ahora |
|-------|----------------|
| `youtube_rss._scrape_channel_id` | Prioriza `feeds/videos.xml?channel_id=UC…` del HTML (link `rss+xml`); sin fallback genérico |
| `youtube_rss.resolve_channel` | Tras resolver, exige que el feed RSS responda (título o vídeos) |
| `/social media add` → `canal` | Texto de ayuda: “Pega el link… el bot lo resuelve solo” |
| `documentacion/usuario/agregar-canal-youtube.md` | Instructivo: pegar link primero; ver código fuente solo como plan B |

Uso normal:

```
/social media add plataforma:YouTube canal:https://www.youtube.com/@TuUsuario
```

---

## 2026-07-23 — `/broadcast` y `/welcome set_message`: saltos de línea

### Motivo

Ambos comandos recibían el mensaje como parámetro `str` normal de slash
command. En el cliente de Discord, el cuadro de texto de un parámetro de
slash command es de una sola línea (Enter no inserta salto de línea, y si el
usuario pegaba texto con saltos, en la práctica se perdían o el resultado
salía como un bloque de texto corrido). Un `discord.ui.TextInput` con
`style=discord.TextStyle.paragraph` dentro de un Modal sí admite Enter para
saltos de línea reales.

### Cambio

| Archivo | Antes | Ahora |
|---------|-------|-------|
| `cogs/welcome.py` | `/welcome set_message <mensaje>` (parámetro directo) | `/welcome set_message` abre `WelcomeMessageModal` (TextInput paragraph, prellenado con el mensaje actual) |
| `cogs/owner.py` | `/broadcast <mensaje>` (parámetro directo) | `/broadcast` abre `BroadcastMessageModal` (TextInput paragraph); al enviar el modal se muestra la misma confirmación de siempre (`ConfirmBroadcastView`) |

Ningún dato en `database.py` cambió — el mensaje se sigue guardando y
enviando igual, solo cambió cómo se captura la entrada del usuario.

### Verificación

`python3 -m py_compile` sobre ambos cogs + `pytest tests/` (6 passed) — no
hay tests específicos de estos dos comandos (requieren simular una
interacción de Discord), así que quedó sin cobertura automatizada.

### Pendiente

- `documentacion/usuario/manual-de-usuario.md` y `Fronend/index.html`
  actualizados en el mismo commit para reflejar que `/welcome set_message`
  ya no lleva el argumento `<mensaje>` inline.

---

*Última actualización: 26 de julio de 2026 — `/timestamp` interpreta la fecha/hora según zona horaria elegida (default Colombia) en vez de asumir UTC.*

---

## 2026-08-14 — `/play`: fusionar resolución + descarga en una sola llamada a yt-dlp

### Motivo

El usuario reportó demasiada latencia entre pedir una canción con `/play` y
que empezara a sonar. Cada `/play` hacía **dos** llamadas completas e
independientes a yt-dlp: `_extract_metadata()` (solo resolvía título/URL) y
luego `_download_audio()`, que volvía a resolver el video **desde cero**
(mismo challenge JS de YouTube vía Deno, misma autenticación con cookies)
antes de recién ahí descargar el archivo. Como el bot corre en una IP de
datacenter (Oracle Cloud), ese challenge + autenticación es un costo fijo no
trivial por canción, y se estaba pagando dos veces en vez de una.

No se tocó el streaming directo de la URL de audio a FFmpeg — sigue
descargándose a disco antes de reproducir, porque streamear la URL de
`googlevideo.com` directo da 403 (la URL queda atada a la sesión que resolvió
el challenge, y el servidor no tiene esa sesión). Eso ya se intentó y se
revirtió antes (commit `c510b6d`), está documentado en
`cogs/music.py:28-34` y en `documentacion/operaciones/guia-mantenimiento-bot.md`
sección 7, y no es parte de este cambio.

### Cambio

| Pieza | Antes | Ahora |
|-------|-------|-------|
| `cogs/music.py` → `_extract_metadata()` | Resolvía título/URL sin descargar (1ª llamada a yt-dlp) | Eliminada |
| `cogs/music.py` → `_download_audio()` | Recibía la URL ya resuelta y volvía a resolver + descargar (2ª llamada a yt-dlp) | Recibe el `search` crudo del usuario (nombre o URL) y resuelve + descarga en **una sola** llamada a yt-dlp; acepta un callback opcional `on_metadata_ready(title)` disparado vía `progress_hooks` de yt-dlp en cuanto se conoce el título, sin esperar a que termine la descarga completa |
| `cogs/music.py` → `play()` | Llamaba a `_extract_metadata()` y luego a `_download_audio()` con el resultado | Envía un placeholder "🔎 Buscando…", llama una sola vez a `_download_audio()`, y el mensaje se edita a "🔍 Encontré: X — descargando…" en cuanto el callback dispara |
| Mensaje de error | Distinguía "no pude encontrar" (fallo en metadata) de "no pude descargar" (fallo en descarga) | Un solo mensaje genérico: "No pude encontrar o descargar la canción solicitada." (ya no se puede distinguir la causa con una sola llamada) |

No se tocó `YTDL_OPTIONS`, `FFMPEG_OPTIONS`, `_advance_queue`, la estructura
de `self.queues`, ni ningún otro comando del cog.

### Verificación

`python3 -m py_compile cogs/music.py` + `pytest tests/` (5 passed). El test
`test_extract_metadata_returns_none_on_download_error` en `tests/test_music.py`
se eliminó (función ya no existe) y su cobertura quedó consolidada en
`test_download_audio_returns_none_on_download_error`, que sigue verificando
que `DownloadError` se capture sin dejar la interacción "pensando".

No se probó en vivo contra un canal de voz real ni se midió la reducción
real de latencia (requiere credenciales/entorno de Discord y de YouTube que
no están disponibles en este entorno de desarrollo) — pendiente de que el
usuario lo valide en producción.

### Pendiente

- Evaluadas pero descartadas por ahora (a pedido del usuario, para mantener
  el cambio de bajo riesgo): caché de canciones ya descargadas por video ID
  (evita re-descargar canciones repetidas), y prefetch de la 2ª+ canción de
  la cola mientras suena la actual (hace casi instantáneo encolar mientras
  hay música sonando). Quedan documentadas como fases 2 y 3 si se necesita
  más velocidad más adelante.


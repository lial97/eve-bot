# Pruebas Bot — Fase 2

Checklist de pruebas que faltan antes de publicar el bot. La Fase 1 (¿responde
cada comando?) ya se hizo — ver `../historial/bitacora-de-versiones.md`. Esta fase prueba que
el bot **aguante producción real**: varios servidores, APIs caídas, permisos mal
configurados, y que los datos sobrevivan a un reinicio o una caída del servidor.

Marca cada casilla a medida que la pruebes. Si algo falla, anota el resultado
debajo de la prueba antes de pasar a la siguiente.

- - -
## 1\. Multi-servidor (concurrencia entre guilds)

El bot está diseñado para que cada servidor tenga su propia configuración ( 
`guild_id` en cada tabla), pero nunca se ha probado con más de un servidor real
a la vez.

- [x] Invita el bot a un **segundo servidor** de prueba (aparte del principal).
- [x] Configura canales/roles distintos en cada uno con `/config channel` y `/config
  role`.
- [ ] Configura una watchlist de zKill **distinta** en cada servidor (`/zkill
  corporacion`).
- [ ] Provoca un warning (`/warn`) en el servidor A y confirma que **no aparece** en
  el servidor B.
- [x] Activa `eve_online` en el servidor A y desactívalo en el B (`/togglemodulo` o `
  /config module`) — confirma que `/config show` refleja cada uno por separado.
- [x] Reproduce música en ambos servidores **al mismo tiempo** (`/play` en A y B) —
  confirma que las colas no se mezclan.
- [ ] Provoca una baja que haga match en la watchlist de ambos servidores a la vez
  — confirma que cada uno recibe su propia notificación, sin duplicarse ni
  mezclarse.

## 2\. Resiliencia si una API externa falla

Simula caídas apagando temporalmente tu conexión, usando una API key inválida a
propósito, o (si tienes forma) bloqueando el dominio en tu firewall/hosts por
un minuto.

- [ ] `/precio \\\<item>` con ESI inalcanzable → ¿responde con un mensaje de error
  claro, o la interacción se queda "pensando" hasta fallar sola (los 3 segundos
  de Discord)?
- [x] `/lol` con `RIOT_API_KEY` vencida (las de desarrollo duran 24h) → ¿el mensaje
  de error explica qué pasó, o es un error genérico?
- [ ] `/pubg` con `PUBG_API_KEY` inválida → mismo chequeo.
- [ ] `/fit` sin `ANTHROPIC_API_KEY` configurada → ¿falla con un mensaje claro al
  usuario, o se cae silenciosamente?
- [ ] Desconecta la red un momento mientras zKill está corriendo → ¿se reconecta
  solo cuando vuelve la red, sin loop agresivo? (Revisa los logs: debe verse el
  backoff exponencial, no reintentos cada segundo.)

**Resultado esperado en todos los casos:** un mensaje de error en Discord que
explique qué pasó (no una interacción que se queda cargando y falla sola), y en
los logs del bot, suficiente detalle para saber qué falló sin tener que
reproducir el error de nuevo.

## 3. Permisos y jerarquía de roles

- [x] Con una cuenta que **no** es administrador, intenta `/ban`, `/kick`, `/timeout`
  → debe rechazar con mensaje de permisos, no ejecutar nada.
- [x] Como admin, intenta banear a **otro administrador** → decide qué comportamiento
  quieres (¿debería bloquearse? ¿permitirse con confirmación?) y confirma que
  el bot hace lo que decidiste, no algo distinto sin querer.
- [x] Intenta aplicar `/timeout` a alguien con un rol **más alto** que el tuyo → debe
  rechazar (ya tiene el chequeo, confirmar que funciona).
- [ ] Baja el rol del bot por debajo del rol de un miembro y trata de moderarlo →
  el bot debe avisar que no tiene permisos suficientes, no fallar en silencio.
- [x] Verifica que `/sync` y `/limpiarsync` sigan bloqueados para no-administradores.

## 4\. Persistencia y respaldo de datos

`bot.db` es un único archivo SQLite local — no hay respaldo automático.

- [ ] Detén el bot, haz una copia de `proyecto-luna/bot.db`, vuelve a arrancarlo →
  confirma que toda la configuración, warnings y prestigio siguen intactos.
- [ ] Simula pérdida de datos: renombra `bot.db` a otro nombre y arranca el bot →
  debe crear una base nueva vacía sin crashear (comportamiento esperado, pero
  confírmalo).
- [ ] Define una estrategia real de respaldo antes de publicar (ver sección de la
  guía de publicación: [`../operaciones/guia-publicacion.md`](../operaciones/guia-publicacion.md)) — por ejemplo, un cron simple que copie `bot.db` a otro
  disco/carpeta cada noche.
- [ ] Prueba restaurar desde una copia de respaldo y confirma que el bot arranca
  normal con esos datos.

## 5\. Rate limits agregados (varios servidores a la vez)

- [ ] Con el bot en 2+ servidores, dispara `/precio` en ambos casi al mismo tiempo →
  confirma que ninguno se queda esperando más de lo normal.
- [ ] Revisa cuántas peticiones por segundo hace zKill (R2Z2) en los logs —
  confirma que respeta el límite documentado (no más de ~10-20 req/s).
- [ ] Si tienes varios servidores con `/lol`/`/tft` activos, prueba varias consultas
  seguidas → una key de desarrollo de Riot tiene límites bajos (20 req/s, 100
  req/2min); confirma qué pasa cuando se excede (¿mensaje claro o error crudo?).

## 6\. Logs y monitoreo

Ahora mismo los logs solo se ven en la terminal donde corre el bot.

- [ ] Confirma que los errores de cada módulo quedan identificados con el nombre
  del módulo (ej. `ERROR:cogs.eve_online.zkill:...`), no solo un traceback
  genérico.
- [ ] Decide y prueba una forma de enterarte si el bot se cae estando fuera de la
  terminal (ver opciones en la guía de publicación: systemd + alertas, un canal
  de Discord de "estado", etc.).
- [ ] Prueba que el bot se reinicie solo si el proceso muere inesperadamente
  (systemd con `Restart=on-failure`, o el gestor de procesos que uses).

## 7\. AutoMod — falsos positivos y falsos negativos

- [ ] Manda un link de YouTube normal → no debe borrarse (bug ya corregido,
  confirmar que sigue así).
- [ ] Manda un link de un dominio claramente no confiable (uno de prueba) → debe
  puntuar y activar la regla esperada.
- [ ] Sube una imagen con texto de scam adentro → confirma que el OCR la detecta
  (requiere Tesseract instalado, ver requerimientos).
- [ ] Sube una imagen normal sin texto sospechoso → no debe generar falsos
  positivos.
- [ ] Prueba los 3 umbrales (`warn_threshold`, `delete_threshold`, `timeout_threshold`
  ) con mensajes que crucen cada línea, uno a la vez.

## 8\. Música — casos límite

- [ ] `/play` con una búsqueda que no da resultados → mensaje de error claro.
- [ ] `/stop` sin nada reproduciéndose → mensaje de error claro, no un crash.
- [ ] `/resume` sin nada pausado → mensaje de error claro.
- [ ] Saca al bot del canal de voz manualmente (arrástralo o desconéctalo desde
  Discord) mientras reproduce → confirma que el bot no queda en un estado
  inconsistente (revisa `/join` después, debe volver a funcionar normal).
- [ ] `/playlist` con la cola vacía → mensaje claro, no un embed vacío raro.

## 9\. Legal y datos personales

- [ ] Redactar Términos de Servicio (ver plantilla en la guía de publicación).
- [ ] Redactar Política de Privacidad — el bot guarda IDs de Discord, warnings,
  mensajes de moderación, prestigio; hay que declararlo.
- [ ] Publicar ambos documentos en una URL accesible (necesario si el bot llega a
  100+ servidores, buena práctica desde ya).

## 10\. Prueba de arranque limpio (instalación desde cero)

Simula ser alguien nuevo instalando el bot por primera vez, siguiendo
exactamente `../desarrollo/guia-instalacion.md` sin usar ningún atajo que ya sepas de memoria.

- [ ] Clona/descomprime el proyecto en una carpeta nueva.
- [ ] Sigue la guía paso a paso, sin saltarte nada.
- [ ] Confirma que el bot arranca sin errores siguiendo solo la documentación.
- [ ] Anota cualquier paso confuso o que falte — corrígelo en la guía.

- - -
## Resumen: qué falta para integrar / decidir antes de publicar

Esto no son bugs, son decisiones o trabajo pendiente:

- `/fit`: descartado por ahora según tu propia nota ("no se integrará").
- `/lol`\** / `/tft`\**: funcionan con key de desarrollo de Riot (dura 24h). Hay
  que solicitar una **Production Key** en developer.riotgames.com para no tener
  que regenerarla a mano cada día — proceso de aprobación de Riot, puede tardar.
- **Respaldo de `bot.db`**: no hay ninguno automatizado todavía — definir uno
  antes de publicar (punto 4 de este checklist).
- **Monitoreo**: no hay forma de enterarte si el bot se cae sin estar mirando la
  terminal — definir algo antes de publicar (punto 6).
- **Legal**: Términos de Servicio y Política de Privacidad no existen todavía.
- **Hosting definitivo**: si sigues corriendo el bot desde tu máquina de
  desarrollo, hay que moverlo a algo que corra 24/7 (ver guía de publicación).

# Manual de Usuario — Luna Bot

> Todos los comandos son **slash commands** (`/comando`). No hay comandos con `!`.
> `/ayuda` dentro de Discord siempre muestra la lista actualizada de lo que está
> activo en tu servidor — este manual es la versión detallada de esa misma lista.

## 1. Primeros pasos

- Escribe `/` en cualquier canal donde esté el bot para ver los comandos disponibles.
- `/ayuda` sin argumentos: lista todos los comandos agrupados por categoría.
- `/ayuda <comando>`: muestra el uso detallado de un comando específico, incluyendo
  subcomandos (ej. `/ayuda zkill corporacion`).
- Algunos comandos requieren permisos de administrador o moderador — si no tienes
  permisos, Discord ni siquiera te los va a mostrar como opción, o el bot te
  avisará que no tienes permisos suficientes.

## 2. Administración del bot (`/config`, `/modulos`...)

Solo administradores del servidor.

| Comando | Qué hace |
|---|---|
| `/config show` | Muestra todos los canales, roles y umbrales configurados — solo los de módulos activos. |
| `/config channel <tipo> <#canal>` | Asigna un canal a una función (bienvenida, logs de mod, verificación, killmails, anuncios, logs de config). |
| `/config role <tipo> <@rol>` | Asigna un rol a una función (verificado, no verificado, inactivo, cuenta nueva). |
| `/config module <módulo> <enable/disable>` | Activa/desactiva un módulo (alternativa a `/togglemodulo`). |
| `/config automod_setup` | Configura umbrales y estado del AutoMod. |
| `/config automod_list <acción> <lista> <item>` | Añade/quita dominios o palabras de la whitelist/blacklist. |
| `/config automod_scores` | Ajusta cuántos puntos suma cada regla del AutoMod. |
| `/modulos` | Lista todos los módulos del bot, su estado (activo/inactivo) y qué hace cada uno. |
| `/togglemodulo <módulo>` | Activa/desactiva un módulo en `modules.json` (con autocompletado). Requiere reiniciar o `/recargar` para aplicar. |
| `/recargar <módulo>` | Recarga un módulo sin reiniciar el bot completo (con autocompletado). |
| `/sync [guild_id]` | Re-sincroniza slash commands **por servidor**. Sin argumento: borra comandos globales en Discord y re-sincroniza **todos** los servidores (emergencia). Con `guild_id` (`current` o un ID): solo ese servidor. |
| `/limpiarsync [guild_id]` | Re-sincroniza el servidor actual (o el indicado). Útil si ves comandos fantasma o duplicados. |
| `/estado` | Muestra el servidor actual y los módulos activos. |
| `/ayuda [comando]` | Ayuda general o de un comando específico. |

## 3. Bienvenida (`/welcome`)

El módulo se activa/desactiva con `/togglemodulo welcome`.
Si el módulo está activo **y** hay un canal configurado, se envían mensajes
automáticamente. No hay `/welcome enable` ni `/welcome disable`.

| Comando | Qué hace |
|---|---|
| `/welcome set_channel <canal>` | Define el canal (con canal + módulo activo = bienvenidas activas). |
| `/welcome set_message` | Abre un formulario para escribir el mensaje (admite varias líneas con Enter — a diferencia de un parámetro normal de slash command). |
| `/welcome preview` | Muestra cómo se vería el mensaje sin publicarlo de verdad. |
| `/welcome status` | Muestra la configuración actual. |
| `/welcome reset` | Limpia canal y mensaje (deja de enviar hasta volver a configurar canal). |

## 4. Moderación

| Comando | Qué hace |
|---|---|
| `/verify <miembro>` | Marca a un miembro como verificado. |
| `/unverify <miembro>` | Quita la verificación. |
| `/warn <miembro> <razón>` | Registra una advertencia (el usuario recibe un DM). |
| `/warns <miembro>` | Muestra el historial de advertencias de alguien. |
| `/kick <miembro> [razón]` | Expulsa a un miembro. |
| `/ban <miembro> [razón] [días de mensajes a borrar]` | Banea a un miembro. |
| `/softban <miembro> [razón]` | Banea y desbanea de inmediato — limpia mensajes recientes sin dejarlo baneado permanentemente. |
| `/unban <user_id> [razón]` | Quita un baneo (por ID, ya que el usuario no está en el servidor). |
| `/timeout <miembro> <minutos> [razón]` | Aplica un timeout temporal. |
| `/purge <cantidad>` | Borra varios mensajes de golpe en un canal. |
| `/slowmode <segundos>` | Configura el modo lento de un canal. |
| `/addscam <dominio o palabra>` | Añade algo a la lista negra de AutoMod (scam). |
| `/addpermitido <dominio>` | Añade un dominio a la whitelist de AutoMod (se suma a la lista por defecto, no la reemplaza). |
| `/verificarmensaje <texto>` | Analiza un texto y muestra qué puntaje de AutoMod obtendría, sin publicarlo. |

**AutoMod automático:** además de estos comandos, el bot analiza cada mensaje (y el
texto dentro de imágenes adjuntas) y advierte, borra, o aplica timeout automático
según el puntaje configurado con `/config automod_setup`.

## 5. Actividad e inactividad

| Comando | Qué hace |
|---|---|
| `/inactividad` | Fuerza ya mismo la revisión de inactividad (normalmente corre sola cada 24h). |

Si tenías el rol de inactivo y vuelves a escribir, se te quita automáticamente al
instante — no hace falta esperar a la próxima revisión.

## 6. Prestigio

El módulo se activa/desactiva con `/togglemodulo prestige`.
No hay `/prestige enable` ni `/prestige disable`.

| Comando | Qué hace |
|---|---|
| `/prestigio [miembro]` | Muestra los puntos de prestigio de alguien (o los tuyos si no especificas). |
| `/rankprestigio` | Top 10 de prestigio del servidor. |
| `/prestigioup <miembro> <puntos> [razón]` | Otorga prestigio manualmente (admin). |
| `/prestigiodown <miembro> [razón]` | Penaliza a un usuario (admin). |
| `/prestigioreset <miembro>` | Reinicia el prestigio de alguien a 0 (admin). |
| `/prestige status` | Confirma que el módulo está activo en este servidor (admin). |

**Baneo automático:** si los puntos de un miembro llegan a **-10 o menos**
(por acumulación de `/prestigiodown`), el bot lo banea automáticamente del
servidor. `/prestigiodown` aplica una penalización aleatoria entre -0.1 y
-3.0 puntos por uso — ten esto en cuenta antes de penalizar repetidamente a
la misma persona.

## 7. Utilidades

| Comando | Qué hace |
|---|---|
| `/timestamp <día> <mes> <año> <hora> <minuto> <estilo>` | Genera un timestamp con formato nativo de Discord. |
| `/report <mensaje>` | Reporta un problema o sugerencia directo al dueño del bot (no a los admins de tu servidor). Máximo un reporte por minuto por persona. |

## 8. Música

| Comando | Qué hace |
|---|---|
| `/join` | El bot entra a tu canal de voz actual. |
| `/leave` | El bot sale del canal de voz y vacía la lista de reproducción. |
| `/play <búsqueda o URL>` | Busca y reproduce (o encola si ya suena algo). |
| `/skip` | Salta a la siguiente canción (funciona incluso si está en pausa). |
| `/stop` | **Pausa** la reproducción — no borra la lista ni desconecta. |
| `/resume` | Reanuda justo por donde quedó tras `/stop`. |
| `/playlist` | Muestra la lista de reproducción pendiente. |

> Antes `/stop` borraba toda la lista de reproducción; ahora solo pausa, y
> `/resume` retoma exactamente donde quedó. Si quieres vaciar todo de verdad, usa
> `/leave`.

## 9. EVE Online (módulo `eve_online`)

### Precios de mercado

| Comando | Qué hace |
|---|---|
| `/precio <nombre del item>` | Busca el precio del item en el mercado de Jita (mejor compra, mejor venta, promedios). El nombre debe ser el nombre real del item en el juego (se intenta también con mayúscula inicial automáticamente). |

### zKillboard — notificaciones de bajas

Solo administradores pueden configurar la watchlist; las notificaciones son
automáticas una vez configurada.

| Comando | Qué hace |
|---|---|
| `/zkill corporacion <id>` | Añade una corporación a vigilar (admin). |
| `/zkill alianza <id>` | Añade una alianza a vigilar (admin). |
| `/zkill add_char <id>` | Añade un personaje a vigilar. |
| `/zkill sistema <nombre>` | Añade un sistema solar a vigilar (admin) — ej. un wormhole propio o un hub como Jita/Uedama. Notifica cada kill que ocurra ahí, sin importar quién esté involucrado. |
| `/zkill list` | Muestra la lista de vigilancia actual (corporaciones, alianzas, personajes y sistemas). |
| `/zkill remove <id>` | Quita una entidad de la lista. |
| `/zkill config <valor mínimo> <mostrar kills> <mostrar losses>` | Ajusta filtros de qué se notifica. Los sistemas vigilados no dependen de estos dos toggles: siempre se avisan (sujeto al valor mínimo). |

### Fits (EVE Workbench)

| Comando | Qué hace |
|---|---|
| `/fit <nave>` | Busca fits publicados en [EVE Workbench](https://eveworkbench.com/fits) para esa nave (nombre exacto). Muestra los más recientes y, al elegir uno, el detalle completo en formato EFT. No usa IA ni requiere ninguna API key. |

### Noticias oficiales

Automático — no requiere comando. El bot publica noticias nuevas de EVE Online cada
6 horas en el canal de anuncios configurado.

## 10. LunaGG — perfiles de otros juegos

El módulo se activa/desactiva con `/togglemodulo lunagg` (o `/config module lunagg`).
No existe `/lunagg enable` / `disable`.

| Comando | Qué hace |
|---|---|
| `/lol <usuario> <región>` | Perfil de League of Legends. `usuario` en formato `Nombre#TAG`. |
| `/tft <usuario> <región>` | Perfil de Teamfight Tactics, mismo formato de usuario. |
| `/pubg <usuario> [plataforma]` | Perfil de PUBG (nombre exacto de jugador). En PC la región geográfica no importa: todas comparten el shard Steam. |

**Nota:** requiere `RIOT_API_KEY` y `PUBG_API_KEY` configuradas para funcionar.

## 11. Rol automático (AutoRole)

| Comando | Qué hace |
|---|---|
| `/autorole set <@rol>` | Define el rol que se asigna automáticamente a nuevos miembros. |
| `/autorole view` | Muestra el rol configurado actualmente. |
| `/autorole disable` | Quita el rol configurado (no apaga el módulo; para eso usa `/togglemodulo autorole`). |

## 12. Donaciones

| Comando | Qué hace |
|---|---|
| `/donate` | Muestra el link de PayPal para apoyar el bot (mensaje efímero, solo lo ves tú). |

El enlace se configura con `PAYPAL_DONATE_URL` en el `.env`. `/donate` vive
dentro del cog de administración y siempre está disponible — no es un módulo
y no se puede desactivar con `/togglemodulo`.

## 13. Redes sociales (`/social`)

El módulo se activa/desactiva con `/togglemodulo social` (o `/config module social`).
Antes de usarlo, un administrador debe configurar el canal (y opcionalmente un rol de
mención) con `/config channel` (tipo "Canal de redes sociales") y `/config role` (tipo
"Rol alertas sociales") — no existe `/social channel`, el canal se define solo desde
`/config`.

| Comando | Qué hace |
|---|---|
| `/social status` | Estado del módulo (activo/inactivo), canal, rol, cuántas suscripciones hay por plataforma, y si las API keys de Twitch/Kick están configuradas. |
| `/social media add <plataforma> <canal> [mensaje]` | Añade un canal a vigilar. `canal` acepta el link (o `@usuario`/ID) — el bot lo resuelve solo. `mensaje` es la plantilla del aviso (opcional; tiene autocompletado con las variables disponibles). |
| `/social media remove <plataforma> <canal>` | Quita un canal de la lista de vigilancia. |
| `/social media list [plataforma]` | Lista los canales vigilados (todas las plataformas o solo una). |

Hay un límite de canales por plataforma por servidor (`/social status` muestra cuántos
llevas usados).

### Plantillas de mensaje

Si no defines `mensaje` al añadir un canal, se usa una plantilla por defecto según la
plataforma:

| Plataforma | Plantilla por defecto |
|---|---|
| Twitch / Kick | `{rol} {nombre} está en vivo — {url}` |
| YouTube | `{rol} {nombre} subió un video nuevo — {url}` |

Variables disponibles: `{rol}` (mención del rol configurado; se omite si no hay rol),
`{nombre}` (nombre del creador), `{plataforma}`, `{url}`, `{juego}` (vacío en YouTube).

**Nota:** Twitch requiere `TWITCH_CLIENT_ID`/`TWITCH_CLIENT_SECRET` y Kick requiere
`KICK_CLIENT_ID`/`KICK_CLIENT_SECRET` (los configura el dueño del bot en `.env`).
YouTube funciona sin key (usa RSS); `YOUTUBE_API_KEY` es opcional.

## 14. Preguntas frecuentes

**¿Por qué no veo un comando que sé que existe?**
El módulo al que pertenece probablemente está desactivado en este servidor. Un
administrador puede revisar con `/modulos` y activarlo con `/togglemodulo`.

**¿Por qué `/precio` no encuentra mi item?**
La búsqueda necesita el nombre exacto del item tal como aparece en el juego (el
bot prueba automáticamente con la primera letra en mayúscula, pero no hace
búsqueda parcial/difusa).

**Veo el mismo comando dos veces en el selector `/`.**
Pídele a un administrador que ejecute `/limpiarsync` (o `/sync guild_id:current`)
en el servidor. Si el problema es generalizado, `/sync` sin parámetros (borra
globales + re-sync de todos los servidores).

**Escribí al bot por privado (DM), ¿pasa algo?**
No — el bot ignora completamente los mensajes directos, no hay ningún comando ni
procesamiento de texto libre por DM.

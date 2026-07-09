# Arquitectura del Proyecto

## 1. Visión general

Este proyecto es un bot de Discord modular para comunidades de EVE Online. La arquitectura está diseñada en torno a:

- `main.py`: arranque del bot
- `config.py`: configuración central desde `.env`
- `database.py`: persistencia con SQLite y SQLAlchemy
- `modules.json`: habilita/deshabilita cogs
- `cogs/`: lógica de cada módulo independiente
- `utils/`: funciones compartidas y acceso a APIs externas

## 2. Estructura de archivos

### Raíz del proyecto

- `.env`: variables de entorno del bot
- `proyecto-luna/`: código fuente principal
- `modules.json`: configuración de módulos cargados

### Dentro de `proyecto-luna/`

- `main.py`: inicializa la base de datos, carga cogs y arranca el bot
- `config.py`: lee variables de entorno y define constantes globales
- `database.py`: define modelos y funciones de acceso a datos
- `cogs/`: cada archivo es un módulo/cog del bot
- `utils/`: helpers para APIs de EVE y otras funciones auxiliares

## 3. Flujo de inicialización en `main.py`

1. Crea la base de datos con `init_db()`.
2. Lee `modules.json` para conocer los módulos disponibles.
3. Para cada módulo con `enabled: true`, carga la extensión desde `MODULE_EXTENSIONS`.
4. Conecta el bot a Discord con `DISCORD_TOKEN`.
5. Sincroniza los slash commands en `on_ready()` usando `bot.tree.sync()`.

## 4. Configuración y constantes en `config.py`

- `DISCORD_TOKEN`: token del bot.
- `DATABASE_PATH`: ruta del fichero SQLite.
- `DATABASE_URL`: URL de conexión para SQLAlchemy.
- `NEW_ACCOUNT_DAYS` / `INACTIVITY_DAYS`: parámetros de moderación.
- `EVE_CORP_ID`: ID de corporación para zKill.
- `EVE_REGION_JITA`: región de mercado para precios.
- `ANTHROPIC_API_KEY`: clave para el módulo de IA de fit.
- `MODULE_EXTENSIONS`: mapa de nombres lógicos a rutas de `cogs`.

## 5. Persistencia en `database.py`

### Modelos principales

- `Prestige`: guarda puntos de prestigio por usuario y guild.
- `MemberActivity`: almacena la última actividad de un usuario.
- `GuildConfig`: guarda configuración por servidor.

### Funciones importantes

- `get_or_create_guild_config(guild_id)`: devuelve o crea la configuración del servidor.
- `update_guild_config(guild_id, **kwargs)`: actualiza campos de configuración.
- `init_db()`: crea las tablas necesarias si no existen.

## 6. Carga de módulos flexibles

Cada cog se instalada como extensión de Discord.py.

- `modules.json` contiene un objeto `modules` con cada módulo y su estado.
- `main.py` usa `MODULE_EXTENSIONS` para resolver la ruta Python del cog.
- Módulos deshabilitados no se cargan al arrancar.

## 7. Diseño de cogs

Cada archivo en `cogs/` sigue el patrón:

- clase derivada de `commands.Cog`
- `async def setup(bot)` para añadir el cog
- listeners y comandos relacionados con la funcionalidad del módulo

### Módulos principales

- `admin.py`: administración, configuración y slash commands.
- `welcome.py`: mensajes de bienvenida automáticos.
- `moderation.py`: sistema completo de moderación (kick/ban/softban/unban/timeout/purge/slowmode/warn) + AutoMod por puntaje de riesgo.
- `roles.py`: seguimiento de actividad e inactividad (rol automático + comando manual `/inactividad`).
- `prestige.py`: sistema de prestigio con puntos y ranking.
- `timestamps.py`: conversión de fechas a formato Discord.
- `music.py`: reproducción de audio en voz.
- `zkill.py`: notificaciones de killmails vía **Websocket** de zKillboard (`wss://zkillboard.com/websocket/`, canal `killstream`), no vía RedisQ. **Deshabilitado actualmente en `modules.json`.**
- `prices.py`: consultas de precios de mercado EVE. **Deshabilitado actualmente en `modules.json`.**
- `events_eve.py`: noticias oficiales de EVE. **Deshabilitado actualmente en `modules.json`.**
- `fit_advisor.py`: sugerencias de fit mediante IA (Anthropic). **Deshabilitado actualmente en `modules.json`.**
- `autorole.py`: asignación automática de roles a nuevos miembros.

## 8. Arquitectura de `admin.py`

`admin.py` tiene dos capas:

- comandos legacy `!` para compatibilidad
- comandos slash con `/config`, `/help`, `/status`, `/modulos`, `/recargar`, `/togglemodulo`

También implementa vistas interactivas de Discord UI para seleccionar canales sin introducir IDs manualmente.

## 9. Integración de APIs externas

### EVE Online

- `utils/eve_api.py` ofrece acceso a la API ESI y a zKillboard, incluyendo `ZKILL_WS_URL = "wss://zkillboard.com/websocket/"`.
- `prices.py` y `zkill.py` consumen estos helpers.
- `events_eve.py` consume feeds RSS oficiales de EVE.
- **Nota:** `zkill.py` se suscribe al canal global `killstream`, que recibe **todos** los killmails del juego (~10/seg en horas pico) y filtra en el propio bot contra la watchlist de cada servidor. Es funcional, pero más pesado que filtrar del lado del servidor. Si el volumen de servidores/entidades vigiladas crece mucho, vale la pena revisar canales de suscripción más específicos (por corporación/alianza) que ofrece el mismo websocket.

### Anthropic

- `fit_advisor.py` usa la biblioteca `anthropic` para generar recomendaciones de fit.
- Solo funciona si `ANTHROPIC_API_KEY` está disponible y la librería está instalada.

## 10. Asincronía y tareas de fondo

El bot usa:

- `@commands.Cog.listener()` para eventos de Discord
- `@tasks.loop(...)` para tareas periódicas
- `wait_until_ready()` antes de iniciar tareas recurrentes

Ejemplos:

- `Roles.check_inactivity`: revisa inactividad cada 24 horas.
- `Zkill.check_kills`: revisa killmails cada minuto.
- `EventsEve.check_news`: comprueba noticias cada 6 horas.

## 11. Consideraciones de despliegue

- Ejecuta el bot desde `proyecto-luna/`.
- Mantén el token y las claves secretas fuera del repositorio.
- Si modificas `modules.json`, reinicia el bot.
- Si agregas un módulo nuevo, añádelo a `MODULE_EXTENSIONS` en `config.py`.

## 12. Flujo de datos

1. El bot recibe un evento (mensaje, miembro, ready).
2. El cog correspondiente procesa el evento o comando.
3. Si necesita datos, consulta `database.py` o `utils`.
4. Envía mensajes de Discord o actualiza la base de datos.

## 13. Sincronización de slash commands — cuidado con `/sync <guild_id>`

`main.py` sincroniza los comandos **globalmente** en cada arranque (`bot.tree.sync()`). Además, `admin.py` expone `/sync`, que acepta un `guild_id` opcional:

```python
if guild_id:
    self.bot.tree.copy_global_to(guild=guild)
    synced = await self.bot.tree.sync(guild=guild)
```

Esto crea una **copia local de los comandos específica para ese servidor**, independiente de la copia global. Si se usa `/sync current` (o con un ID) y luego se sigue sincronizando solo de forma global, ese servidor queda con dos registros de cada comando (uno global, uno local congelado), y Discord los muestra como entradas duplicadas en el buscador de `/` aunque tengan el mismo nombre.

**Regla práctica:** usa `/sync <guild_id>` solo en un servidor de pruebas, y limpia la copia local antes de dejarlo en paz. Para esto existe el comando `/limpiarsync [guild_id]` (`cogs/admin.py`), que ejecuta exactamente:

```python
bot.tree.clear_commands(guild=guild)
await bot.tree.sync(guild=guild)
```

Solo administradores pueden usarlo. Si ves comandos duplicados en algún servidor, ejecuta `/limpiarsync` ahí una vez y listo.

## 14. Mejora incremental

Este diseño facilita:

- agregar nuevos cogs sin tocar `main.py`
- habilitar/deshabilitar lógica desde `modules.json`
- mantener la configuración persistente por servidor
- separar la lógica de EVE de la lógica de bot

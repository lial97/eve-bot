# Guía de Publicación — Luna Bot

Checklist para llevar el bot de "funciona en mi servidor de pruebas" a
"publicado y sostenible en el tiempo". Para el día a día operativo del
servidor ya desplegado, ver
[`guia-mantenimiento-bot.md`](guia-mantenimiento-bot.md). Para el estado
actual de qué está probado y qué no, ver
[`../calidad/pruebas-bot-fase-2.md`](../calidad/pruebas-bot-fase-2.md).

Las secciones marcadas `[COMPLETAR: ...]` necesitan una decisión tuya (legal,
de negocio, o de infraestructura real) que no se puede inventar por ti —
indican exactamente qué falta decidir.

## 1. Hosting 24/7

El bot necesita correr de forma continua, no solo mientras tu máquina de
desarrollo está encendida.

- [ ] Confirmar que el proceso corre como servicio systemd con
      `Restart=on-failure` (se reinicia solo si el proceso muere
      inesperadamente) — ver `guia-mantenimiento-bot.md` sección 1.
- [ ] `[COMPLETAR: nombre/proveedor real del hosting si cambia de Oracle Cloud,
      o confirmar que Oracle Cloud es definitivo]`

## 2. Respaldo de `bot.db`

`bot.db` es un único archivo SQLite local — sin respaldo automático, toda la
configuración, warnings, prestigio y watchlists de zKill/social se pierden
si el disco del servidor se pierde.

- [ ] `[COMPLETAR: definir destino real del backup — otro disco, un bucket,
      un repo privado separado, etc.]`
- [ ] Ejemplo de cron simple de referencia (ajustar ruta y destino real antes
      de usar):
      ```bash
      # /etc/cron.d/lunabot-backup — copia diaria a las 3:00 AM
      0 3 * * * ubuntu cp ~/luna-bot/eve-bot/proyecto-luna/bot.db \
        /ruta/de/respaldo/bot.db.$(date +\%Y\%m\%d)
      ```
- [ ] Definir cuántas copias retener (evitar que los backups llenen el disco
      indefinidamente — rotar o purgar las más viejas).
- [ ] Probar la restauración al menos una vez: copiar un respaldo sobre
      `bot.db`, reiniciar el bot, confirmar que arranca normal con esos
      datos.

## 3. Link de invitación

- [ ] Generar el link definitivo desde el Developer Portal (OAuth2 → URL
      Generator) con los scopes y permisos de
      `../desarrollo/requerimientos-sistema.md` sección 4.
- [ ] `[COMPLETAR: dónde se publica el link — landing page
      (documentacion/landing/plantilla.html), servidor de Discord propio,
      bio de alguna red social, etc.]`
- [ ] Si el bot va a estar en más de un puñado de servidores, activar
      **Public Bot** en el Developer Portal (paso 4 de
      `../desarrollo/guia-instalacion.md`) si aún no está activo.

## 4. Legal — Términos de Servicio y Política de Privacidad

El bot guarda en `bot.db`: IDs de Discord, warnings y mensajes de
moderación, puntos de prestigio, watchlists de zKill, suscripciones de
redes sociales. Si el bot va a estar en servidores de terceros (no solo el
tuyo), conviene declarar esto formalmente — y es obligatorio en la práctica
a partir de cierta escala (100+ servidores lo exige Discord).

- [ ] `[COMPLETAR: Política de Privacidad — nombre de la organización/persona
      responsable, jurisdicción, contacto de contacto para solicitudes de
      borrado de datos]`
- [ ] `[COMPLETAR: Términos de Servicio — reglas de uso aceptable, límite de
      responsabilidad, qué pasa si expulsan al bot (ver database.py
      delete_guild_data: se borra todo automáticamente al salir de un
      servidor, eso sí ya está implementado y se puede declarar tal cual)]`
- [ ] Publicar ambos documentos en una URL pública y estable (pueden vivir
      en este mismo repo, ej. `documentacion/legal/`, servidos como HTML
      simple, o en la landing).
- [ ] Enlazar esa URL desde el Developer Portal (campos de Privacy Policy /
      Terms of Service de la aplicación) una vez publicados.

## 5. Antes de anunciar públicamente

- [ ] Repasar la fase 2 de pruebas completa:
      `../calidad/pruebas-bot-fase-2.md` (multi-servidor, APIs caídas,
      permisos, rate limits, AutoMod, música, arranque limpio).
- [ ] `RIOT_API_KEY` de producción solicitada (la de desarrollo expira cada
      24h — ver `../desarrollo/guia-instalacion.md`).
- [ ] Monitoreo básico: forma de enterarte si el bot se cae sin estar
      mirando la terminal. `[COMPLETAR: mecanismo elegido — canal de
      Discord de estado, alerta externa, healthcheck, etc.]`

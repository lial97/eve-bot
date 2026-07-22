# Documentación — Luna Bot

Índice por audiencia. Si acabas de llegar al proyecto, empieza por el [README del repo](../README.md) y luego la [guía de instalación](desarrollo/guia-instalacion.md).

---

## Usuario (Discord)

| Documento | Para qué |
|-----------|----------|
| [manual-de-usuario.md](usuario/manual-de-usuario.md) | Lista detallada de slash commands. Dentro de Discord, `/ayuda` siempre refleja lo activo en tu servidor. |
| [agregar-canal-youtube.md](usuario/agregar-canal-youtube.md) | Cómo añadir un canal de YouTube a `/social media add` pegando el link (sin tocar código). |

## Desarrollo e instalación

| Documento | Para qué |
|-----------|----------|
| [arquitectura.md](desarrollo/arquitectura.md) | Cómo está organizado el código, módulos, sync por guild, APIs externas. |
| [guia-instalacion.md](desarrollo/guia-instalacion.md) | De cero a bot corriendo (Discord Developer Portal, `.env`, módulos). |
| [requerimientos-sistema.md](desarrollo/requerimientos-sistema.md) | Software del SO, paquetes Python, variables de entorno, permisos de Discord. |

## Operaciones (producción)

| Documento | Para qué |
|-----------|----------|
| [guia-mantenimiento-bot.md](operaciones/guia-mantenimiento-bot.md) | Oracle Cloud, systemd, cookies de YouTube, deno, checklist cuando `/play` falla. |
| [guia-publicacion.md](operaciones/guia-publicacion.md) | Hosting 24/7, respaldos de `bot.db`, link de invitación, checklist legal. |

## Historial

| Documento | Para qué |
|-----------|----------|
| [bitacora-de-versiones.md](historial/bitacora-de-versiones.md) | Resumen cronológico por versión. |
| [bitacora.md](historial/bitacora.md) | Detalle día a día (contexto, motivo, verificación). |

## Calidad

| Documento | Para qué |
|-----------|----------|
| [pruebas-bot-fase-2.md](calidad/pruebas-bot-fase-2.md) | Checklist de pruebas antes de publicar (multi-servidor, APIs caídas, etc.). |

## Landing

| Archivo | Para qué |
|---------|----------|
| [landing/plantilla.html](landing/plantilla.html) | Página de invitación / presentación (no es índice de docs). |

---

*Última reorganización: julio 2026.*

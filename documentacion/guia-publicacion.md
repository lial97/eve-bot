# Guía de Publicación — Luna Bot

Todo lo que falta para que cualquiera pueda invitar el bot a su servidor de
Discord, con presupuesto ajustado. Dividido en lo **obligatorio** y lo
**opcional pero recomendado**.

---

## 1. Lo obligatorio: que el bot esté siempre encendido

Hoy el bot corre en tu máquina de desarrollo. Para publicarlo necesitas que
corra 24/7 en algún lado que no dependa de que tu computadora esté prendida.

### Opciones de hosting, de más barata a más cara

| Opción | Costo | Notas |
|---|---|---|
| **Oracle Cloud Free Tier** | Gratis permanente | VM ARM (4 core / 24GB RAM) gratis para siempre, no es un trial. La mejor opción con presupuesto cero. Pide tarjeta para verificar identidad, pero no cobra si te quedas en el tier gratis. |
| **Railway / Fly.io** | Gratis con límites, luego ~$5/mes | Más fácil de configurar que una VM completa, pero el tier gratis tiene límites de horas/RAM. |
| **VPS económico (Hetzner, Contabo)** | ~€4-5/mes | Control total, mismo tipo de setup que tu máquina actual. |
| **Raspberry Pi / PC propia** | Gratis (ya la tienes) | Sirve si no te importa que el bot se caiga si se corta la luz/internet en tu casa. |

### Paso a paso con Oracle Cloud Free Tier (recomendado si el presupuesto es $0)

1. Crea una cuenta en [cloud.oracle.com](https://cloud.oracle.com) (pide tarjeta, no cobra en el tier gratis).
2. Crea una instancia de cómputo (Compute Instance) con la forma **"Always Free"** — Ampere A1, Ubuntu.
3. Conéctate por SSH.
4. Instala lo que pide `requerimientos-sistema.md`:
   ```bash
   sudo apt update
   sudo apt install -y python3 python3-venv ffmpeg tesseract-ocr tesseract-ocr-eng tesseract-ocr-spa sqlite3 git
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
5. Sube tu proyecto (git clone, scp, o el método que prefieras).
6. Sigue `guia-instalacion.md` desde el Paso 3 en adelante.
7. Configura el bot para que **se reinicie solo** si se cae — con `systemd`:

   Crea `/etc/systemd/system/lunabot.service`:
   ```ini
   [Unit]
   Description=Luna Bot Discord
   After=network.target

   [Service]
   Type=simple
   User=tu_usuario
   WorkingDirectory=/ruta/a/eve-bot
   ExecStart=/home/tu_usuario/.local/bin/uv run python proyecto-luna/main.py
   Restart=on-failure
   RestartSec=10

   [Install]
   WantedBy=multi-user.target
   ```

   Actívalo:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable lunabot
   sudo systemctl start lunabot
   sudo systemctl status lunabot   # confirmar que quedó corriendo
   ```

   Ver logs en vivo:
   ```bash
   sudo journalctl -u lunabot -f
   ```

Con esto el bot corre 24/7, y si se cae por cualquier motivo, `systemd` lo
vuelve a levantar solo a los 10 segundos.

## 2. Lo obligatorio: respaldo de la base de datos

`bot.db` es un único archivo — si el servidor se pierde, se pierde todo. Un
cron simple resuelve esto sin pagar nada extra:

```bash
crontab -e
```

Agrega una línea que copie la base de datos cada noche a otra carpeta (o a
otro disco si tienes uno montado):

```cron
0 3 * * * cp /ruta/a/eve-bot/proyecto-luna/bot.db /ruta/a/respaldos/bot-$(date +\%Y\%m\%d).db
```

Si quieres respaldo fuera del mismo servidor (recomendado — si el servidor se
pierde entero, un respaldo en el mismo disco no sirve de nada), sube esa
copia a algún almacenamiento externo gratuito (Google Drive, Backblaze B2 con
su capa gratuita, etc.) con un script adicional o una tarea programada.

## 3. El link de invitación (no necesitas dominio para esto)

Esto es un malentendido común: **invitar el bot a un servidor no requiere
dominio ni página web**, solo el link de invitación de Discord.

1. [discord.com/developers/applications](https://discord.com/developers/applications) → tu aplicación.
2. **Bot** → activa **Public Bot**.
3. **OAuth2 → URL Generator**:
   - Scopes: `bot`, `applications.commands`.
   - Bot Permissions: los que necesitan tus módulos activos (moderación, voz, gestión de roles/mensajes — ver `requerimientos-sistema.md` sección 4).
4. Copia la URL generada. Esa URL, compartida donde sea (Discord, redes, tu landing page), es todo lo que alguien necesita para invitar el bot.

## 4. Lo opcional pero recomendado: dominio y landing page

No es obligatorio, pero ayuda a que el bot se vea serio y te da un lugar
central para el link de invitación, el manual, y (más adelante) los Términos
de Servicio.

### Dominio

- Precio: ~$1-12/año dependiendo de la extensión (Porkbun, Namecheap).
- **Alternativa gratis:** usa GitHub Pages con el subdominio que te dan gratis
  (`tuusuario.github.io/luna-bot`), sin pagar dominio propio.

### Página / dashboard de invitación

Te preparé una landing page lista para usar más abajo en esta conversación —
solo hay que subirla. La forma más simple y gratuita:

1. Crea un repositorio en GitHub (puede ser el mismo del bot, o uno aparte
   solo para la página).
2. Sube el archivo `index.html` que te doy a la raíz del repo (o a una
   carpeta `docs/`).
3. Ve a **Settings → Pages** en el repositorio → activa GitHub Pages apuntando
   a esa rama/carpeta.
4. En un par de minutos, tu página queda publicada en
   `https://tuusuario.github.io/nombre-del-repo/`.
5. Si compraste un dominio propio, en **Settings → Pages** hay un campo para
   "Custom domain" — apunta el DNS de tu dominio según te indique GitHub ahí.

## 5. Legal: Términos de Servicio y Política de Privacidad

**Cuándo es obligatorio:** si el bot llega a 100+ servidores, Discord exige
verificación, y la verificación pide estas dos URLs. Es buena práctica
tenerlos desde antes, porque el bot ya guarda datos de las personas
(IDs de Discord, historial de warnings, mensajes de moderación, prestigio).

### Qué debe decir la Política de Privacidad (mínimo)

- Qué datos guarda el bot: IDs de Discord (usuario y servidor), historial de
  advertencias/moderación, puntos de prestigio, configuración del servidor.
  Aclarar que **no** guarda contraseñas ni datos de pago.
- Por qué los guarda: para que funcionen los comandos de moderación,
  prestigio y configuración por servidor.
- Cuánto tiempo se guardan: mientras el bot esté en el servidor (o defínelo
  tú: ej. "hasta que un administrador los borre o el bot sea expulsado").
- Con quién se comparten: con nadie, salvo lo que ya es público en Discord
  (usar `/lol`, `/tft`, `/pubg`, `/precio` envía la consulta que el usuario
  pide a servicios externos como Riot, PUBG o ESI — vale la pena mencionarlo).
- Cómo pedir que se borren tus datos: dar un contacto (tu email o servidor de
  soporte).

### Qué debe decir los Términos de Servicio (mínimo)

- Uso aceptable: no usar el bot para spam, abuso, o violar las reglas de
  Discord.
- El bot se ofrece "tal cual", sin garantía de disponibilidad 100% del tiempo.
- Puedes suspender el acceso de un servidor que abuse del bot.
- Cambios a los términos: puedes actualizarlos, avisando por el servidor de
  soporte o el changelog.

Puedo redactarte ambos documentos completos en `.md`, listos para subir junto
a la landing page, si quieres — dime y te los preparo.

## 6. Monitoreo básico (para enterarte si el bot se cae)

Con presupuesto ajustado, la opción más simple:

- **`systemd` con `Restart=on-failure`** (ya cubierto en el paso 1) — soluciona
  la mayoría de caídas solo, sin que tengas que enterarte en el momento.
- **Un canal de Discord de "estado"**: agrega un `on_ready`/`on_disconnect`
  que mande un mensaje a un canal privado cuando el bot se conecta o se
  desconecta — gratis, ya tienes la infraestructura.
- **UptimeRobot** (gratis hasta cierto límite): si más adelante agregas un
  pequeño servidor web de "health check" al bot, UptimeRobot puede avisarte
  por email/Discord si deja de responder.

## 7. Checklist final antes de anunciar el bot públicamente

- [ ] Bot corriendo en hosting 24/7, con reinicio automático configurado.
- [ ] Respaldo de `bot.db` configurado y probado (restaurar una copia de verdad).
- [ ] Todos los ítems de `pruebas-bot-fase-2.md` revisados.
- [ ] Landing page publicada con el link de invitación y el manual de usuario.
- [ ] Términos de Servicio y Política de Privacidad publicados.
- [ ] `RIOT_API_KEY` de producción solicitada (o aceptar que hay que
  regenerarla cada 24h mientras tanto).
- [ ] Permisos del link de invitación revisados — solo lo que el bot
  realmente necesita, nada de "Administrator" salvo que sea imprescindible.

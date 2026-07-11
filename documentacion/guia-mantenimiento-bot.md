# Guía de Mantenimiento — Luna Bot (Oracle Cloud)

Resumen de todo lo que resolvimos configurando el bot en producción, para
consulta rápida cuando vuelva a pasar algo parecido. Pensada para repasar y
entender el porqué de cada paso, no solo copiar comandos a ciegas.

- - -
## 1\. Conectarte al servidor por SSH

Desde tu computadora (donde tienes el archivo `.key`):

```bash
ssh -i ssh-key-2026-07-11.key ubuntu@149.130.174.26
```
- El archivo `.key` es tu llave privada — sin ella no puedes entrar. No la
  compartas ni la subas a ningún repositorio.
- Una vez dentro, ya estás en la terminal del servidor (Oracle Cloud), no en tu
  propia máquina.

### Copiar archivos hacia el servidor (`scp`)

Para subir un archivo desde tu computadora al servidor, se hace **desde tu
computadora**, no desde dentro del servidor:

```bash
scp -i ssh-key-2026-07-11.key archivo.txt ubuntu@149.130.174.26:/ruta/destino/en/el/servidor/
```
- - -
## 2\. El bot corre como servicio de `systemd` — ya no depende de la terminal

Antes, si cerrabas la terminal (o se cortaba el SSH), el proceso `python3 main.py`
moría con ella, porque era un proceso "hijo" de esa sesión. Ahora el bot corre
como un **servicio del sistema**, independiente de cualquier terminal.

El servicio vive en `/etc/systemd/system/lunabot.service`:

```ini
[Unit]
Description=Luna Bot Discord
After=network.target
[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/luna-bot/eve-bot/proyecto-luna
ExecStart=/home/ubuntu/luna-bot/eve-bot/.venv/bin/python3 main.py
Restart=on-failure
RestartSec=10
[Install]
WantedBy=multi-user.target
```
`Restart=on-failure` significa que si el bot se cae por un error, `systemd` lo
vuelve a levantar solo a los 10 segundos (`RestartSec=10`), sin que tengas que
hacer nada.

### Comandos que vas a usar seguido


|Qué quieres hacer|Comando|
|-|-|
|Ver si el bot está corriendo|`sudo systemctl status lunabot`|
|Reiniciar el bot (ej: después de editar código)|`sudo systemctl restart lunabot`|
|Apagar el bot|`sudo systemctl stop lunabot`|
|Prenderlo de nuevo|`sudo systemctl start lunabot`|
|Ver los logs en vivo (como veías el `python3 main.py` en pantalla)|`sudo journalctl -u lunabot -f`|

`sudo systemctl status lunabot` en verde (`active (running)`) = todo bien. Si
sale en rojo (`failed` o `inactive`), revisa los logs con `journalctl` para ver
el error.

`Ctrl+C` dentro de `journalctl -f` solo cierra la vista de logs — **no** apaga el
bot. Para apagarlo de verdad usa `sudo systemctl stop lunabot`.

### ⚠️ No corras el bot manualmente Y como servicio al mismo tiempo

Si además de tener el servicio activo, corres `python3 main.py` a mano en una
terminal (o dentro de tmux), vas a tener **dos instancias del bot** corriendo a
la vez, y va a duplicar respuestas y comandos en Discord. Antes de arrancar el
servicio, asegúrate de que no quede ningún proceso manual corriendo (`Ctrl+C` en
esa terminal si lo tenías abierto).

- - -
## 3\. Cómo y por qué se rompe la reproducción de música

YouTube bloquea las peticiones que detecta como "no humanas" — y un servidor en
la nube (Oracle Cloud, en este caso) usa una **IP de datacenter**, que YouTube
marca mucho más agresivo que una IP residencial de casa. Por eso el bot fallaba
en el servidor aunque funcionara perfecto en tu computadora.

La solución tiene tres partes, y las tres tienen que estar bien para que
funcione:

1.  **Cookies** de una cuenta de YouTube dedicada (autentican al bot como una
    sesión real).
2.  `deno` instalado (resuelve el "challenge" de JavaScript que YouTube exige
    antes de entregar el video).
3.  **Descargar el audio a archivo temporal** en vez de streamear la URL directa
    a FFmpeg (las URLs de YouTube están atadas a la sesión que resolvió el
    challenge; FFmpeg pidiéndola por su cuenta, aunque copie los headers,
    recibe 403).

Todo esto ya está resuelto en el código actual de `cogs/music.py`. Esta sección
es para cuando algo de esto se rompa de nuevo con el tiempo.

- - -
## 4\. Renovar las cookies de YouTube (cuando `/play` empiece a fallar otra vez)

Las cookies **no duran para siempre** — YouTube las rota como medida de
seguridad. Cuando `/play` deje de funcionar, este es casi siempre el primer
sospechoso.

### Cómo exportarlas bien (para que duren más)

- Usa una cuenta de Google/YouTube **dedicada solo para esto**, nunca tu cuenta
  personal (riesgo de que la marquen/restrinjan).
- Idealmente, usa un **perfil de navegador separado**, exclusivo para esa cuenta.
- En Chrome/Firefox, con sesión iniciada en esa cuenta, entra a `youtube.com` y
  usa la extensión **"Get cookies.txt LOCALLY"**.
- En la ventana de la extensión, dale a **"Export"** (no "Export All Cookies" —
  eso exportaría cookies de todos los sitios, no solo YouTube).
- **Sube el archivo al servidor de inmediato**, sin volver a navegar por YouTube
  con ese perfil mientras tanto. Cada petición que hagas en el navegador
  después de exportar puede rotar los tokens y dejar el archivo que ya
  descargaste obsoleto.

### Subirlo al servidor

Desde tu computadora:

```bash
scp -i ssh-key-2026-07-11.key cookies.txt ubuntu@149.130.174.26:/home/ubuntu/luna-bot/eve-bot/proyecto-luna/cookies.txt
```
Esto sobrescribe el archivo viejo automáticamente (mismo nombre, misma ruta —
no hace falta borrar nada a mano).

### Confirmar que las cookies nuevas funcionan (antes de reiniciar el bot)

```bash
cd /home/ubuntu/luna-bot/eve-bot/proyecto-luna
source ../.venv/bin/activate
yt-dlp --cookies cookies.txt "https://www.youtube.com/watch?v=jWQx2f-CErU"
```
- Si descarga el video sin errores → las cookies sirven, reinicia el bot: `sudo
  systemctl restart lunabot`.
- Si sale `"The provided YouTube account cookies are no longer valid"` → se
  rotaron otra vez antes de que las subieras. Repite la exportación, esta vez
  subiendo el archivo apenas lo descargues, sin navegar de por medio.

- - -
## 5\. `deno` — el runtime de JavaScript que necesita yt-dlp

YouTube exige resolver un desafío de JavaScript antes de entregar la URL de
audio. yt-dlp necesita un runtime de JS instalado para resolverlo — usamos `deno`
.

### Verificar que sigue instalado y accesible

```bash
which deno
deno --version
```
Si `which deno` no devuelve nada, el PATH de esa sesión no lo tiene cargado
(recuerda: `.bashrc` solo se aplica a shells interactivas — una sesión abierta
antes de instalarlo no lo va a ver hasta que la cierres y abras una nueva, o
hagas `source ~/.bashrc`).

**Esto ya no debería afectar al bot** porque en `cogs/music.py` le dimos la ruta
absoluta al binario, así no depende del PATH del proceso:

```python
"js_runtimes": {"deno": {"path": "/home/ubuntu/.deno/bin/deno"}},
```
Si en algún momento reinstalas o mueves deno, verifica que esa ruta (
`/home/ubuntu/.deno/bin/deno`) siga siendo correcta.

### Si `deno` desaparece o hay que reinstalarlo

```bash
sudo apt install -y unzip   # requisito del instalador
curl -fsSL https://deno.land/install.sh | sh
echo 'export PATH="$HOME/.deno/bin:$PATH"' >> ~/.bashrc
source ~/.bashrc
deno --version
```
- - -
## 6\. Checklist rápido cuando `/play` falla

Sigue este orden — cada paso descarta una causa distinta:

1.  **¿El bot está corriendo?**

```bash
sudo systemctl status lunabot
```
2.  **¿Qué error exacto sale?**

```bash
sudo journalctl -u lunabot -f
```
    Prueba     `/play    ` en Discord mientras miras esto, y lee el error real.

3.  **¿Es un problema de cookies?** Busca en el log algo como `"cookies are no
    longer valid"` o `"Sign in to confirm you're not a bot"` → ve a la sección 4
    (renovar cookies).
4.  **¿Es un problema de deno / challenge de JS?** Busca `"n challenge solving
    failed"` o `"No supported JavaScript runtime"` → ve a la sección 5
    (verificar deno).
5.  **¿Es un 403 al reproducir (no al buscar)?** Si la descarga funciona pero
    falla justo al sonar en el canal de voz, revisa que `cogs/music.py` siga
    usando el enfoque de descargar a archivo temporal (`_download_audio`) y no
    esté streameando la URL de YouTube directamente a FFmpeg.

- - -
## 7\. Recordatorio de arquitectura del bot (para orientarte en el código)

- `main.py` — arranca el bot y carga los módulos (`cogs/`).
- `cogs/` — cada archivo es un módulo de comandos (música, moderación,
  bienvenida, EVE Online, etc.). `modules.json` controla cuáles están activos.
- `cogs/music.py` — todo lo de `/play`, `/skip`, `/stop`, etc. Aquí viven las
  opciones de yt-dlp (`YTDL_OPTIONS`) y la ruta a `cookies.txt`.
- `cookies.txt` — vive en `
  /home/ubuntu/luna-bot/eve-bot/proyecto-luna/cookies.txt`. Es el archivo que
  hay que renovar (sección 4).
- `bot.db` — la base de datos SQLite del bot (warnings, prestigio, configuración
  por servidor). Vale la pena respaldarla de vez en cuando (ver `
  documentacion/guia-publicacion.md`, sección 2, para un cron simple de
  respaldo).
- `.venv/` — el entorno virtual de Python con todas las dependencias instaladas
  (discord.py, yt-dlp, etc.), en `/home/ubuntu/luna-bot/eve-bot/.venv`.

import asyncio
import re
import discord
import logging
import hashlib
import time
import io

# Importaciones opcionales para robustez
try:
    import httpx
    HAS_HTTPX = True
except ImportError:
    HAS_HTTPX = False

try:
    import tldextract
    HAS_TLDEXTRACT = True
except ImportError:
    HAS_TLDEXTRACT = False

try:
    from PIL import Image
    import pytesseract
    # Verificar si el binario de tesseract existe en el sistema
    pytesseract.get_tesseract_version()
    HAS_OCR = True
except Exception:
    HAS_OCR = False
from collections import deque, defaultdict
from database import get_or_create_guild_config, get_automod_list

logger = logging.getLogger(__name__)

# Cache simple para dominios resueltos
URL_CACHE = {}

# Historia de mensajes por usuario para detectar spam/ráfagas.
# Estructura: {(guild_id, user_id): deque([(timestamp, content_hash, channel_id)], maxlen=10)}
# Clave compuesta a propósito: un usuario que está en varios servidores con el
# bot no debe "contaminar" su historial entre ellos — antes la clave era solo
# user_id, así que escribir en dos guilds distintos en pocos segundos podía
# contarse como "ola de canales"/"contenido duplicado" en UNO solo de ellos,
# con timeout automático de por medio.
USER_HISTORY = defaultdict(lambda: deque(maxlen=10))

DEFAULT_WHITELIST = [
    "youtube.com", "youtu.be", "zkillboard.com", "eveonline.com",
    "evemarketer.com", "janice.e-351.com", "discord.com", "twitch.tv",
    "github.com", "reddit.com", "wikipedia.org", "google.com"
]

DEFAULT_BLACKLIST = [
    "bit.ly", "tinyurl.com", "short.io", "cutt.ly", "rb.gy", "tiny.cc",
    "shorturl.at", "ow.ly"
]

DEFAULT_SCAM_WORDS = [
    "free nitro", "giveaway", "casino", "crypto", "bitcoin", "wallet",
    "deposit", "withdraw", "claim your reward", "click here", "limited time",
    "nft mint", "airdrop", "elon musk", "mrbeast", "guaranteed", "100x profit"
]

# Patrones regex para detección avanzada
PATRON_WALLET_CRYPTO = re.compile(r'0x[a-fA-F0-9]{20,}')  # Wallet Ethereum
PATRON_WALLET_BTC    = re.compile(r'[13][a-km-zA-HJ-NP-Z1-9]{25,34}')  # Wallet Bitcoin
PATRON_MONTO_DINERO  = re.compile(r'\$\s*\d{3,}')  # Montos como $2700

class AutoModService:
    @staticmethod
    async def resolve_url(url: str) -> str:
        """
        Sigue las redirecciones de una URL y retorna la URL final real.
        Utiliza caché para evitar peticiones repetidas.
        """
        if not HAS_HTTPX:
            return url
            
        if url in URL_CACHE:
            return URL_CACHE[url]
        
        try:
            # Usamos HEAD para no descargar todo el contenido, solo seguir cabeceras
            async with httpx.AsyncClient(follow_redirects=True, timeout=5.0) as client:
                response = await client.head(url)
                final_url = str(response.url)
                URL_CACHE[url] = final_url
                return final_url
        except Exception as e:
            logger.debug(f"Error resolviendo URL {url}: {e}")
            return url

    @staticmethod
    def extract_domain(url: str) -> str:
        """
        Extrae el dominio (ej: google.com) de una URL completa.
        """
        if not HAS_TLDEXTRACT:
            # Fallback muy básico si no hay tldextract
            try:
                from urllib.parse import urlparse
                return urlparse(url).netloc.lower()
            except Exception:
                return ""

        try:
            ext = tldextract.extract(url)
            if not ext.domain or not ext.suffix:
                return ""
            return f"{ext.domain}.{ext.suffix}".lower()
        except Exception:
            return ""

    @classmethod
    def _check_duplicate_content(cls, guild_id: int, user_id: int, content_hash: str, channel_id: int) -> bool:
        """
        Detecta si el mismo mensaje se envió a múltiples canales en un corto tiempo,
        dentro del mismo servidor.
        """
        history = USER_HISTORY[(guild_id, user_id)]
        now = time.time()
        for ts, h, ch in history:
            # Si el mismo hash aparece en un canal distinto en los últimos 2 minutos
            if now - ts < 120 and h == content_hash and ch != channel_id:
                return True
        return False

    @classmethod
    def _check_message_burst(cls, guild_id: int, user_id: int) -> bool:
        """
        Detecta si un usuario envió demasiados mensajes en pocos segundos,
        dentro del mismo servidor.
        """
        history = USER_HISTORY[(guild_id, user_id)]
        if len(history) < 4:  # Necesitamos al menos 4 previos para que con el actual sumen 5
            return False

        now = time.time()
        count = 1  # Contamos el mensaje actual que se está procesando
        for ts, _, _ in history:
            if now - ts < 10:  # 10 segundos
                count += 1

        return count >= 5

    @classmethod
    def _check_channel_spray(cls, guild_id: int, user_id: int, channel_id: int) -> int:
        """
        Cuenta canales DISTINTOS donde el usuario escribió en los últimos 30
        segundos dentro del MISMO servidor, incluyendo el mensaje actual. Es la
        firma más precisa de una cuenta comprometida o un self-bot: casi ningún
        humano escribe en 3+ canales distintos en medio minuto, a diferencia de
        _check_message_burst (que puede confundir a alguien tecleando rápido en
        UN solo canal) o _check_duplicate_content (que exige el mismo hash exacto
        de contenido, y no detecta un scam con texto ligeramente distinto por
        canal).
        """
        history = USER_HISTORY[(guild_id, user_id)]
        now = time.time()
        channels = {channel_id}
        for ts, _, ch in history:
            if now - ts < 30:
                channels.add(ch)
        return len(channels)

    @classmethod
    async def _analyze_image(cls, attachment: discord.Attachment, scam_words: list, config) -> tuple[int, list]:
        """
        Descarga una imagen, extrae texto mediante OCR y lo analiza.
        """
        if not HAS_OCR:
            return 0, []
        
        score = 0
        rules = []
        
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(attachment.url)
                if response.status_code != 200:
                    return 0, []
                
                image = Image.open(io.BytesIO(response.content))
                # lang="eng+spa" requiere tesseract-ocr-spa instalado
                try:
                    # Ejecutar OCR en un hilo separado para no bloquear el event loop
                    text = await asyncio.to_thread(pytesseract.image_to_string, image, lang="eng+spa")
                    text = text.lower()
                except Exception:
                    # Fallback si spa no está disponible
                    text = await asyncio.to_thread(pytesseract.image_to_string, image, lang="eng")
                    text = text.lower()
                
                if not text.strip():
                    return 0, []
                
                # Buscar palabras de scam
                found_scam = [word for word in scam_words if word in text]
                if found_scam:
                    score += getattr(config, 'automod_score_scam_words', 25)
                    rules.append(f"Imagen: Palabras sospechosas detectadas: {', '.join(found_scam)}")
                
                # Buscar wallets
                if PATRON_WALLET_CRYPTO.search(text) or PATRON_WALLET_BTC.search(text):
                    score += 40 # No hay score específico en DB para esto, usamos el del prompt
                    rules.append("Imagen: Dirección de wallet crypto detectada")
                
                # Buscar montos
                if PATRON_MONTO_DINERO.search(text):
                    score += 15 # No hay score específico en DB para esto, usamos el del prompt
                    rules.append("Imagen: Monto de dinero sospechoso detectado")
                
                # Buscar URLs en la imagen
                urls = re.findall(r'https?://[^\s<>"]+|www\.[^\s<>"]+', text)
                if urls:
                    score += getattr(config, 'automod_score_multiple_urls', 15)
                    rules.append(f"Imagen: URLs detectadas ({len(urls)})")

        except Exception as e:
            logger.error(f"Error analizando imagen {attachment.filename}: {e}")
            
        return score, rules

    @classmethod
    async def analyze_message(cls, message: discord.Message) -> dict:
        """
        Analiza un mensaje basado en las reglas de puntuación.
        Retorna un dict con:
        - score: int
        - rules: list[str] (nombres de las reglas activadas)
        - urls_info: list[dict] (detalle de las URLs encontradas)
        """
        guild_id = message.guild.id
        config = await asyncio.to_thread(get_or_create_guild_config, guild_id)
        
        # Si el sistema está desactivado, no hacemos nada
        if not getattr(config, 'automod_enabled', 0):
            return {"score": 0, "rules": [], "urls_info": []}

        score = 0
        rules_triggered = []
        urls_info = []
        content = message.content.lower()
        
        # 1. Antigüedad de la cuenta
        days_old = (discord.utils.utcnow() - message.author.created_at).days
        if days_old < 7:
            score += config.automod_score_new_account
            rules_triggered.append(f"Cuenta nueva (<7 días): {days_old} días")

        # 2. Detección y Análisis de URLs
        # Regex simple para encontrar URLs
        urls = re.findall(r'https?://[^\s<>"]+|www\.[^\s<>"]+', content)
        
        if urls:
            db_whitelist = await asyncio.to_thread(get_automod_list, guild_id, "whitelist")
            db_blacklist = await asyncio.to_thread(get_automod_list, guild_id, "blacklist")
            
            # FIX: antes esto reemplazaba la whitelist/blacklist por defecto en cuanto el
            # servidor tenía una sola entrada personalizada guardada en la DB, dejando
            # dominios como youtube.com sin protección. Ahora se combinan ambas listas.
            whitelist = set(DEFAULT_WHITELIST) | set(db_whitelist or [])
            custom_blacklist = set(db_blacklist or [])
            blacklist = set(DEFAULT_BLACKLIST) | custom_blacklist

            for url in urls:
                if not url.startswith("http"):
                    url = "http://" + url

                domain = cls.extract_domain(url)
                info = {"original_url": url, "original_domain": domain, "final_domain": domain}

                # ¿Está en lista blanca? (Ignorar)
                if domain in whitelist:
                    info["status"] = "whitelist"
                    urls_info.append(info)
                    continue

                # FIX: antes cualquier coincidencia en `blacklist` (default + personalizada)
                # sumaba siempre automod_score_shortener, así que un dominio de phishing
                # agregado a mano por un admin ("automod_score_blacklist_domain", pensado
                # para pegar fuerte en un hit directo) nunca sumaba ese puntaje salvo que
                # además hubiera una redirección de por medio. Ahora se distingue el origen:
                # dominio agregado a mano por el servidor -> score de blacklist directo;
                # acortador genérico de la lista por defecto -> score de shortener + se
                # sigue resolviendo la redirección como antes.
                if domain in custom_blacklist:
                    score += config.automod_score_blacklist_domain
                    rules_triggered.append(f"Dominio en lista negra del servidor: {domain}")
                    urls_info.append(info)
                elif domain in DEFAULT_BLACKLIST:
                    score += config.automod_score_shortener
                    rules_triggered.append(f"Enlace en lista negra/acortador: {domain}")

                    # Intentar resolver para ver a dónde lleva
                    final_url = await cls.resolve_url(url)
                    final_domain = cls.extract_domain(final_url)
                    info["final_url"] = final_url
                    info["final_domain"] = final_domain

                    if final_domain != domain:
                        if final_domain in custom_blacklist:
                            score += config.automod_score_blacklist_domain
                            rules_triggered.append(f"Redirige a dominio en lista negra del servidor: {final_domain}")
                        elif final_domain in blacklist:
                            score += config.automod_score_blacklist_domain
                            rules_triggered.append(f"Redirige a otro dominio bloqueado: {final_domain}")
                        elif final_domain not in whitelist:
                            score += config.automod_score_unknown_domain
                            rules_triggered.append(f"Redirige a dominio desconocido: {final_domain}")
                    urls_info.append(info)
                else:
                    # Dominio desconocido (no es whitelist ni blacklist directa)
                    score += config.automod_score_unknown_domain
                    rules_triggered.append(f"Dominio desconocido: {domain}")
                    urls_info.append(info)

            # Múltiples URLs en el mismo mensaje
            if len(urls) >= 2:
                score += config.automod_score_multiple_urls
                rules_triggered.append(f"Múltiples enlaces detectados ({len(urls)})")

        # 3. Palabras de Scam
        db_scam_words = await asyncio.to_thread(get_automod_list, guild_id, "scam_word")
        scam_words = db_scam_words if db_scam_words else DEFAULT_SCAM_WORDS
        
        found_scam = []
        for word in scam_words:
            if word in content:
                found_scam.append(word)
        
        if found_scam:
            score += config.automod_score_scam_words
            rules_triggered.append(f"Palabras de scam detectadas: {', '.join(found_scam)}")

        # 4. Menciones masivas (Mass Ping)
        if len(message.mentions) > 4:
            score += config.automod_score_mass_ping
            rules_triggered.append(f"Menciones excesivas: {len(message.mentions)}")

        # 5. Patrón de Spam (Mensaje largo con muchos puntos)
        if len(content) > 60 and content.count(".") > 8:
            score += config.automod_score_spam_pattern
            rules_triggered.append("Patrón sospechoso (longitud y exceso de puntuación)")

        # 6. Detección de duplicados (Cross-channel)
        hash_data = content.encode()
        if message.attachments:
            # Incluir información de adjuntos para que mensajes sin texto pero con distintas imágenes tengan hashes distintos
            for att in message.attachments:
                hash_data += f"|{att.filename}:{att.size}".encode()
        
        content_hash = hashlib.md5(hash_data).hexdigest()
        user_id = message.author.id
        
        if cls._check_duplicate_content(guild_id, user_id, content_hash, message.channel.id):
            score += getattr(config, 'automod_score_duplicate', 45)
            rules_triggered.append("Contenido duplicado en múltiples canales")

        # 7. Detección de ráfagas (Burst)
        if cls._check_message_burst(guild_id, user_id):
            score += getattr(config, 'automod_score_burst', 25)
            rules_triggered.append("Ráfaga de mensajes detectada (Spam)")

        # 8. Ola de canales (posible cuenta comprometida / self-bot)
        distinct_channels = cls._check_channel_spray(guild_id, user_id, message.channel.id)
        if distinct_channels >= 3:
            score += getattr(config, 'automod_score_channel_spray', 70)
            rules_triggered.append(
                f"Ola de canales: {distinct_channels} canales distintos en 30s "
                f"(posible cuenta comprometida o self-bot)"
            )

        # 9. Análisis de imágenes (OCR)
        if message.attachments:
            for attachment in message.attachments:
                if attachment.content_type and "image" in attachment.content_type:
                    img_score, img_rules = await cls._analyze_image(attachment, scam_words, config)
                    score += img_score
                    rules_triggered.extend(img_rules)

        # Actualizar historial
        USER_HISTORY[(guild_id, user_id)].append((time.time(), content_hash, message.channel.id))

        return {
            "score": score,
            "rules": rules_triggered,
            "urls_info": urls_info
        }

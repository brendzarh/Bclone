from __future__ import annotations

import logging
import os

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


logger = logging.getLogger(__name__)
# Telegram counts the 4096-unit limit in UTF-16 code units, so astral
# characters (most emoji) cost two units each. Stay well below it.
MAX_TELEGRAM_MESSAGE = 3900


def telegram_length(text: str) -> int:
    """Length as Telegram counts it (UTF-16 code units), not Python characters."""
    return len(text.encode('utf-16-le', errors='surrogatepass')) // 2


def _chunks(text: str, limit: int = MAX_TELEGRAM_MESSAGE) -> list[str]:
    """Keep Telegram messages below its size limit, without dropping text."""
    if telegram_length(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = ''
    current_length = 0
    for line in text.splitlines(keepends=True):
        line_length = telegram_length(line)
        if line_length > limit:
            # A single over-long line: split it by code point so a surrogate
            # pair is never separated, measuring each piece in UTF-16 units.
            if current:
                chunks.append(current)
                current = ''
                current_length = 0
            piece = ''
            piece_length = 0
            for char in line:
                char_length = telegram_length(char)
                if piece_length + char_length > limit:
                    chunks.append(piece)
                    piece, piece_length = '', 0
                piece += char
                piece_length += char_length
            if piece:
                chunks.append(piece)
        elif current_length + line_length > limit:
            chunks.append(current)
            current = line
            current_length = line_length
        else:
            current += line
            current_length += line_length
    if current:
        chunks.append(current)
    return chunks


def truncate(text: str, limit: int = MAX_TELEGRAM_MESSAGE, suffix: str = '\n...truncated') -> str:
    """Cut a reply to one Telegram message without splitting a surrogate pair."""
    if telegram_length(text) <= limit:
        return text
    budget = max(0, limit - telegram_length(suffix))
    kept = ''
    used = 0
    for char in text:
        char_length = telegram_length(char)
        if used + char_length > budget:
            break
        kept += char
        used += char_length
    return kept.rstrip() + suffix


def send_telegram(chat_id: int | str, text: str) -> bool:
    token = os.getenv('TELEGRAM_BOT_TOKEN', '').strip()
    if not token or not chat_id:
        logger.warning('Telegram delivery is not configured: check the bot token and destination chat ID')
        return False

    for chunk in _chunks(text):
        try:
            response = requests.post(
                f'https://api.telegram.org/bot{token}/sendMessage',
                json={'chat_id': chat_id, 'text': chunk},
                timeout=10,
            )
        except requests.RequestException as exc:
            # Request exceptions can contain the URL, which contains the bot token.
            logger.warning('Telegram delivery failed: %s', type(exc).__name__)
            return False

        if not response.ok:
            logger.warning('Telegram rejected delivery: HTTP %s', response.status_code)
            return False
        try:
            payload = response.json()
        except ValueError:
            logger.warning('Telegram returned an invalid response')
            return False
        if not isinstance(payload, dict) or payload.get('ok') is not True:
            logger.warning('Telegram did not confirm delivery')
            return False
    return True


def notify_owner(text: str) -> bool:
    chat_id = os.getenv('TELEGRAM_ALERT_CHAT_ID', '').strip() or os.getenv('OWNER_TELEGRAM_ID', '').strip()
    return send_telegram(chat_id, text)


def send_voice_owner(audio: bytes, audio_format: str, caption: str) -> str:
    """Return sent, retry, or uncertain. Never log a token or message content.

    Telegram offers no idempotency key for sendVoice. If the connection fails
    after submission, it might already have accepted the upload; retrying that
    case automatically could duplicate a sensitive recording.
    """
    token = os.getenv('TELEGRAM_BOT_TOKEN', '').strip()
    chat_id = os.getenv('TELEGRAM_ALERT_CHAT_ID', '').strip() or os.getenv('OWNER_TELEGRAM_ID', '').strip()
    if not token or not chat_id:
        logger.warning('Telegram audio delivery is not configured')
        return 'retry'
    if audio_format not in {'ogg', 'mp3'} or not audio:
        return 'failed'
    mime = 'audio/ogg' if audio_format == 'ogg' else 'audio/mpeg'
    try:
        response = requests.post(
            f'https://api.telegram.org/bot{token}/sendVoice',
            data={'chat_id': chat_id, 'caption': caption[:1024]},
            files={'voice': (f'voice.{audio_format}', audio, mime)},
            timeout=(5, 30),
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        logger.warning('Telegram audio delivery unconfirmed: %s', type(exc).__name__)
        return 'uncertain'

    # An explicit Bot API rejection is safe to retry; a 5xx or malformed
    # response may have happened after acceptance and remains uncertain.
    try:
        payload = response.json()
    except ValueError:
        return 'uncertain'
    if response.ok and isinstance(payload, dict) and payload.get('ok') is True:
        return 'sent'
    if 400 <= response.status_code < 500 and isinstance(payload, dict) and payload.get('ok') is False:
        return 'retry'
    return 'uncertain'

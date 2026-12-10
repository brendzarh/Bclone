"""Point Telegram at this deployment, so a deploy needs no manual step.

Without a registered webhook Telegram has nowhere to deliver commands and the
bot looks dead. This module makes the app reconcile that at startup:

* derive its public URL (``PUBLIC_BASE_URL``, or Railway's
  ``RAILWAY_PUBLIC_DOMAIN``, which every Railway service already has),
* read the currently registered webhook with ``getWebhookInfo``,
* register the correct one only when it is missing or points elsewhere,
* flush a stranded backlog when the URL is already right but Telegram reports
  queued updates (the symptom of a URL that was wrong while you typed).

Secrets and tokens are never logged, and every failure is non-fatal: the
webhook notification path never depends on this succeeding.
"""
from __future__ import annotations

import logging
import os
from urllib.parse import urlsplit

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import telegram_security

logger = logging.getLogger(__name__)

WEBHOOK_PATH = '/telegram/webhook'
TIMEOUT = 10


def _clean_base(value: str) -> str:
    """Return a usable HTTPS origin, or '' when the value cannot be one."""
    value = (value or '').strip().rstrip('/')
    if not value:
        return ''
    if '://' not in value:
        value = 'https://' + value
    if any(char.isspace() or ord(char) < 32 for char in value):
        return ''
    try:
        parsed = urlsplit(value)
        _ = parsed.port  # validates the port syntax and range
    except ValueError:
        return ''
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in ('', '/')):
        return ''
    host = parsed.hostname.lower()
    if host in {'localhost', 'localhost.localdomain'} or host.endswith('.localhost'):
        return ''
    return value


def public_base_url() -> str:
    """Explicit setting first; otherwise the domain Railway injects."""
    explicit = _clean_base(os.getenv('PUBLIC_BASE_URL', ''))
    if explicit:
        return explicit
    return _clean_base(os.getenv('RAILWAY_PUBLIC_DOMAIN', ''))


_state: dict[str, object] = {'status': 'not checked'}


def describe_state() -> str:
    """One sanitized line for /status; describes this process, not the provider."""
    status = str(_state.get('status', 'not checked'))
    base = str(_state.get('base') or '')
    if base:
        return f'{status} (target host: {_host_only(base)})'
    return status


def enabled() -> bool:
    value = os.getenv('TELEGRAM_AUTO_WEBHOOK', '').strip().lower()
    return value not in {'0', 'false', 'no', 'off'}


def _token() -> str:
    return os.getenv('TELEGRAM_BOT_TOKEN', '').strip()


def _call(token: str, method: str, **payload) -> tuple[int, dict | None]:
    try:
        response = requests.post(f'https://api.telegram.org/bot{token}/{method}',
                                 json=payload or None, timeout=TIMEOUT)
    except requests.RequestException as exc:
        # Exception text can contain the token-bearing URL.
        logger.warning('Telegram %s failed: %s', method, type(exc).__name__)
        return 0, None
    try:
        body = response.json()
    except ValueError:
        body = None
    return response.status_code, body if isinstance(body, dict) else None


def _host_only(url: str) -> str:
    try:
        return urlsplit(url).hostname or '(unparseable url)'
    except ValueError:
        return '(unparseable url)'


def ensure_registered(*, force: bool = False) -> bool:
    """Make Telegram deliver updates to this deployment. Never raises."""
    if not force and not enabled():
        return False
    token = _token()
    if not token:
        logger.info('Telegram webhook not checked: TELEGRAM_BOT_TOKEN is not set')
        return False
    base = public_base_url()
    if not base:
        _state.update(status='skipped: PUBLIC_BASE_URL and RAILWAY_PUBLIC_DOMAIN are both blank')
        logger.warning('Telegram webhook not checked: set PUBLIC_BASE_URL (for example '
                       'https://YOUR-APP.up.railway.app) so the bot can point Telegram at itself')
        return False
    desired = base + WEBHOOK_PATH
    secret = telegram_security.configured_secret()
    if secret and not telegram_security.valid_secret(secret):
        logger.error('Telegram webhook not changed: TELEGRAM_WEBHOOK_SECRET is invalid; '
                     'use 1-256 letters, digits, underscores or hyphens')
        return False
    if not secret and telegram_security.secret_required():
        logger.error('Telegram webhook not changed: TELEGRAM_REQUIRE_SECRET is on but '
                     'TELEGRAM_WEBHOOK_SECRET is empty, so every update would be rejected')
        return False

    status, body = _call(token, 'getWebhookInfo')
    if status in (401, 404):
        _state.update(status=f'bot token rejected (HTTP {status})')
        logger.error('Telegram webhook not checked: the bot token was rejected (HTTP %s)', status)
        return False
    info: dict = {}
    if status == 200 and body and body.get('ok'):
        info = body.get('result') if isinstance(body.get('result'), dict) else {}
    else:
        logger.warning('Telegram webhook not checked: getWebhookInfo returned HTTP %s', status)

    current = str(info.get('url') or '')
    pending = info.get('pending_update_count')
    pending = pending if isinstance(pending, int) and pending > 0 else 0

    _state.update(base=base)
    if current == desired and not pending:
        _state.update(status='already correct')
        logger.info('Telegram webhook already points at %s', desired)
        return True

    if current and current != desired:
        logger.warning('Telegram webhook pointed at %s; correcting it to %s',
                       _host_only(current), desired)
    elif pending:
        logger.info('%s queued Telegram update(s) for %s; re-registering to flush them',
                    pending, desired)

    drop = bool(pending and current == desired)
    if os.getenv('TELEGRAM_FORCE_DROP_PENDING', '').strip() in {'1', 'true', 'yes', 'on'}:
        drop = True
    payload = {'url': desired, 'drop_pending_updates': drop}
    if secret:
        payload['secret_token'] = secret
    status, body = _call(token, 'setWebhook', **payload)
    if status == 200 and body and body.get('ok') is True:
        _state.update(status='registered by this process')
        logger.info('Telegram webhook registered: %s', desired)
        return True
    _state.update(status=f'registration rejected (HTTP {status})')
    logger.warning('Telegram rejected the webhook registration (HTTP %s); '
                   'the bot will not answer until it succeeds', status)
    return False

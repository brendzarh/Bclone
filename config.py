from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    """Values consumed by the API clients.

    Webhook, Telegram and voice settings are deliberately read from the
    environment at the point of use (``telegram_security``, ``telnyx_webhook``,
    ``voice_config``); duplicating them here would create a second, silently
    stale source of truth.
    """

    telnyx_api_key: str
    telnyx_api_keys: tuple[str, ...]
    telnyx_base_url: str


def _split_csv(raw: str) -> tuple[str, ...]:
    items: list[str] = []
    for part in raw.replace(';', ',').replace('\n', ',').split(','):
        value = part.strip()
        if value and value not in items:
            items.append(value)
    return tuple(items)


def sync_lookback_hours() -> int:
    try:
        value = int(os.getenv('TELNYX_SYNC_LOOKBACK_HOURS', '48') or '48')
    except ValueError:
        value = 48
    return max(1, min(value, 24 * 30))


def configured_telnyx_api_keys() -> tuple[str, ...]:
    return _split_csv(','.join(filter(None, [
        os.getenv('TELNYX_API_KEYS', ''),
        os.getenv('TELNYX_API_KEY', ''),
        os.getenv('TELNYX_EXTRA_API_KEYS', ''),
    ])))


def load_config(env_file: str = '.env') -> Config:
    """Build a Config from the environment.

    ``env_file`` is optional convenience for local runs; it is only read when
    it exists, so a poll or sync cycle never depends on a missing file.
    """
    try:
        from dotenv import load_dotenv
        if os.path.isfile(env_file):
            load_dotenv(env_file)
    except ImportError:
        pass

    api_keys = configured_telnyx_api_keys()
    if not api_keys:
        raise RuntimeError('Missing TELNYX_API_KEY')

    return Config(
        telnyx_api_key=api_keys[0],
        telnyx_api_keys=api_keys,
        telnyx_base_url=os.getenv('TELNYX_BASE_URL', 'https://api.telnyx.com/v2').rstrip('/'),
    )

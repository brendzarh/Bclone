from __future__ import annotations

import argparse
import json
import os
import sys

import requests

from telegram_commands import menu

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Register the bot's command menu with Telegram (setMyCommands).",
    )
    parser.add_argument(
        '--dry-run', action='store_true',
        help='Print the payload without contacting Telegram.',
    )
    args = parser.parse_args(argv)

    try:
        commands = menu()
    except ValueError as exc:
        print(f'Invalid command menu: {exc}', file=sys.stderr)
        return 1

    if args.dry_run:
        print(json.dumps({'commands': commands}, indent=2))
        return 0

    token = os.getenv('TELEGRAM_BOT_TOKEN', '').strip()
    if not token:
        print('Missing TELEGRAM_BOT_TOKEN', file=sys.stderr)
        return 1

    try:
        response = requests.post(
            f'https://api.telegram.org/bot{token}/setMyCommands',
            json={'commands': commands},
            timeout=30,
        )
    except requests.RequestException as exc:
        # Exceptions can include the bot-token-bearing request URL.
        print(f'Telegram command registration failed: {type(exc).__name__}', file=sys.stderr)
        return 1
    try:
        result = response.json()
    except ValueError:
        result = None
    if not response.ok or not isinstance(result, dict) or result.get('ok') is not True:
        print(f'Telegram command registration failed (HTTP {response.status_code}).', file=sys.stderr)
        return 1
    print(f'Telegram command menu registered ({len(commands)} commands).')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

from __future__ import annotations

import argparse
import json
import os
import sys

import telegram_commands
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
    parser.add_argument(
        '--ignore-disable-flag', action='store_true',
        help='Register even when TELEGRAM_REGISTER_COMMANDS disables startup registration.',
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

    if not os.getenv('TELEGRAM_BOT_TOKEN', '').strip():
        print('Missing TELEGRAM_BOT_TOKEN', file=sys.stderr)
        return 1
    if telegram_commands.register(force=args.ignore_disable_flag):
        print(f'Telegram command menu registered ({len(commands)} commands).')
        return 0
    print('Telegram command registration failed; check TELEGRAM_BOT_TOKEN and TELEGRAM_REGISTER_COMMANDS.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())

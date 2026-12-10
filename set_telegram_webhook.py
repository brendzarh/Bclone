from __future__ import annotations

import argparse
import os
import sys

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import telegram_webhook_setup


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Point Telegram at this deployment without discarding pending updates.',
    )
    parser.add_argument(
        '--drop-pending-updates', action='store_true',
        help='Discard all queued Telegram updates (irreversible; disabled by default).',
    )
    parser.add_argument(
        '--check', action='store_true',
        help='Only report the current registration; change nothing.',
    )
    args = parser.parse_args(argv)

    if not os.getenv('TELEGRAM_BOT_TOKEN', '').strip():
        print('Missing TELEGRAM_BOT_TOKEN', file=sys.stderr)
        return 1
    base = telegram_webhook_setup.public_base_url()
    if not base:
        print('Set PUBLIC_BASE_URL to the deployed HTTPS origin '
              '(for example https://your-app.up.railway.app), '
              'or run this on Railway where RAILWAY_PUBLIC_DOMAIN is provided.',
              file=sys.stderr)
        return 1
    desired = base + telegram_webhook_setup.WEBHOOK_PATH

    if args.check:
        code, body = telegram_webhook_setup._call(
            os.environ['TELEGRAM_BOT_TOKEN'], 'getWebhookInfo',
        )
        if code != 200 or not body or body.get('ok') is not True:
            print(f'Telegram could not report the webhook (HTTP {code}).', file=sys.stderr)
            return 1
        info = body.get('result') or {}
        print(f'desired:  {desired}')
        print(f'current:  {info.get("url") or "(none registered)"}')
        print(f'pending:  {info.get("pending_update_count", 0)}')
        if info.get('last_error_message'):
            print(f'last error: {info["last_error_message"]}')
        print('match' if info.get('url') == desired else 'MISMATCH — run without --check to fix')
        return 0 if info.get('url') == desired else 1

    if args.drop_pending_updates:
        # The setup module only drops updates when flushing a stranded backlog;
        # an explicit request is honoured here.
        os.environ['TELEGRAM_FORCE_DROP_PENDING'] = '1'
    ok = telegram_webhook_setup.ensure_registered(force=True)
    if ok:
        print(f'Telegram webhook points at {desired}')
        return 0
    print('Telegram webhook registration failed; check the token, the URL and the '
          'deploy logs.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())

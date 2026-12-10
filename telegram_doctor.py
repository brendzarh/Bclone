"""Diagnose why the Telegram bot is not responding. Never prints a secret.

Run this where the deployment's variables are available (Railway shell, or a
local machine with the same .env). It makes read-only Telegram API calls:

    python telegram_doctor.py
"""
from __future__ import annotations

import argparse
import os

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import telegram_security

TIMEOUT = 15


def _call(token: str, method: str, **payload) -> tuple[int, dict | None]:
    try:
        response = requests.post(f'https://api.telegram.org/bot{token}/{method}',
                                 json=payload or None, timeout=TIMEOUT)
    except requests.RequestException as exc:
        # Exception text can contain the token-bearing URL.
        print(f'  ! network error: {type(exc).__name__}')
        return 0, None
    try:
        body = response.json()
    except ValueError:
        body = None
    return response.status_code, body if isinstance(body, dict) else None


def _probe_app(base_url: str, secret: str) -> int:
    """Return the number of problems found by the deployment probe."""
    """Check that this deployment answers and rejects a forged update.

    Distinguishes "nothing is listening" from "the app is up but rejects us",
    which look identical from Telegram's side.
    """
    print('6. Deployment reachability')
    base = base_url.strip().rstrip('/')
    if not base:
        print('  note PUBLIC_BASE_URL is not set here, so the deployment check is skipped.')
        return 0
    try:
        health = requests.get(f'{base}/health', timeout=TIMEOUT)
    except requests.RequestException as exc:
        print(f'  FAIL cannot reach {base}/health ({type(exc).__name__}); the service is')
        print('       not running or the URL is wrong, so Telegram has nowhere to deliver.')
        return 1
    if health.status_code != 200:
        print(f'  FAIL {base}/health returned HTTP {health.status_code}')
        return 1
    print(f'  ok   {base}/health responds (the app is running)')
    forged = {'message': {'chat': {'id': 1, 'type': 'private'},
                          'from': {'id': 1}, 'text': '/start'}}
    headers = {'Content-Type': 'application/json'}
    if secret:
        headers['X-Telegram-Bot-Api-Secret-Token'] = 'doctor-wrong-secret'
    try:
        response = requests.post(f'{base}/telegram/webhook', json=forged,
                                 headers=headers, timeout=TIMEOUT)
    except requests.RequestException as exc:
        print(f'  FAIL POST /telegram/webhook failed ({type(exc).__name__})')
        return 1
    if response.status_code == 403 and secret:
        print('  ok   a wrong secret is rejected with 403 (the route is reachable)')
        print('       Telegram must send the same secret registered by set_telegram_webhook.py.')
    elif response.status_code == 403:
        # Legitimate if you simply did not put the secret in this shell, but the
        # deployment does require one; comparing the two is the next step.
        print('  note the deployment rejects updates but no secret is set here.')
        print('       Copy TELEGRAM_WEBHOOK_SECRET from Railway into this shell and run')
        print('       again; the app only accepts the secret Telegram was registered with.')
    elif response.status_code == 200:
        print('  ok   the route accepts a forged update (a 200 with "unauthorized" is expected;')
        print('       the app ignores it because the owner/chat does not match).')
    elif response.status_code == 404:
        print('  FAIL 404: this deployment is too old to have /telegram/webhook, or the')
        print('       webhook URL path is wrong.')
        return 1
    else:
        print(f'  note unexpected HTTP {response.status_code} from /telegram/webhook')
    return 0


def _describe_failure(status: int, body: dict | None) -> str:
    if status in (401, 404):
        return 'the bot token is wrong or was revoked'
    if status == 403:
        return 'the bot was blocked/removed by the user, or is not a member of that chat'
    if status == 400:
        description = str((body or {}).get('description', '')).lower()
        if 'chat not found' in description:
            return 'the chat ID is wrong, or the bot has never been started in that chat'
        if 'not enough rights' in description or 'have no rights' in description:
            return 'the bot lacks permission to post in that chat'
        return f'Telegram rejected the request: {description or "unknown reason"}'
    if status == 0:
        return 'the network call failed (DNS, proxy, or sandbox egress)'
    return f'HTTP {status}' + (f': {body.get("description")}' if body and body.get('description') else '')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Check the Telegram side of the bridge.')
    parser.add_argument('--send-test', action='store_true',
                        help='Also try to send one test message to the alert chat.')
    args = parser.parse_args(argv)

    token = os.getenv('TELEGRAM_BOT_TOKEN', '').strip()
    if not token:
        print('FAIL  TELEGRAM_BOT_TOKEN is not set in this environment.')
        return 1

    problems = 0
    print('1. Bot token')
    status, body = _call(token, 'getMe')
    if status == 200 and body and body.get('ok'):
        me = body.get('result') or {}
        print(f'  ok   @{me.get("username", "?")} (id {me.get("id", "?")})')
    else:
        problems += 1
        print(f'  FAIL {_describe_failure(status, body)}')

    print('2. Webhook registration')
    status, body = _call(token, 'getWebhookInfo')
    if status == 200 and body and body.get('ok'):
        info = body.get('result') or {}
        url = str(info.get('url') or '')
        if not url:
            problems += 1
            print('  FAIL no webhook is registered, so the app never receives commands.')
            print('       Fix: run python set_telegram_webhook.py with PUBLIC_BASE_URL set to the deployed URL.')
            print('       (A running getUpdates poller also disables the webhook.)')
        else:
            print(f'  ok   {url}')
            expected = os.getenv('PUBLIC_BASE_URL', '').strip().rstrip('/')
            if expected and url != f'{expected}/telegram/webhook':
                problems += 1
                print(f'  FAIL expected {expected}/telegram/webhook — Telegram is posting somewhere else.')
        last_error = info.get('last_error_message')
        if last_error:
            problems += 1
            print(f'  FAIL Telegram last failed to deliver to the app: {last_error}')
            if '401' in str(last_error) or 'Unauthorized' in str(last_error):
                print('       A 401 means TELEGRAM_WEBHOOK_SECRET on the server differs from the')
                print('       secret_token registered with Telegram. Re-run set_telegram_webhook.py.')
        if info.get('pending_update_count'):
            print(f'  note {info["pending_update_count"]} update(s) queued but not delivered')
            print('       A number that keeps growing while you type means Telegram cannot')
            print('       reach the app (see the deployment check below).')
        if info.get('last_error_date'):
            print(f'  note last delivery error at {info["last_error_date"]}')
    else:
        problems += 1
        print(f'  FAIL {_describe_failure(status, body)}')

    print('3. Server-side webhook authentication')
    secret = telegram_security.configured_secret()
    if not secret:
        print('  note TELEGRAM_WEBHOOK_SECRET is empty (legacy mode: any POST is accepted)')
        if telegram_security.secret_required():
            problems += 1
            print('  FAIL TELEGRAM_REQUIRE_SECRET is on while the secret is empty, so every')
            print('       update is rejected with 403 and the bot stays silent.')
    elif not telegram_security.valid_secret(secret):
        problems += 1
        print('  FAIL TELEGRAM_WEBHOOK_SECRET has characters Telegram will not send back;')
        print('       every update is rejected. Use only A-Z a-z 0-9 _ -')
    else:
        print('  ok   a valid secret is configured (it must match the registered one)')

    print('4. Owner and destination')
    owner = telegram_security.owner_id()
    if owner:
        print(f'  ok   OWNER_TELEGRAM_ID={owner}')
    else:
        problems += 1
        print('  FAIL OWNER_TELEGRAM_ID is missing or not a positive number, so every')
        print('       owner command is treated as unauthorized.')
        print('       Fix: send /whoami to the bot (it still answers while unconfigured).')
    alert = os.getenv('TELEGRAM_ALERT_CHAT_ID', '').strip() or str(owner or '')
    if not alert:
        problems += 1
        print('  FAIL no alert destination (TELEGRAM_ALERT_CHAT_ID / OWNER_TELEGRAM_ID).')
    else:
        status, body = _call(token, 'getChat', chat_id=alert)
        if status == 200 and body and body.get('ok'):
            chat = body.get('result') or {}
            print(f'  ok   alert chat {alert} ({chat.get("type", "?")})')
        else:
            problems += 1
            print(f'  FAIL cannot use alert chat {alert}: {_describe_failure(status, body)}')

    print('5. Conflicting poller')
    status, body = _call(token, 'getUpdates', timeout=0, limit=1)
    if status == 409:
        print('  note another process is calling getUpdates, which disables webhook delivery.')
        print('       Stop it (or delete its webhook) so Telegram posts to this app instead.')
    elif status == 200:
        print('  note getUpdates answered: no webhook interception; updates are readable')
        print('       by whoever polls. Make sure only one consumer is running.')
    else:
        print(f'  note {_describe_failure(status, body)}')

    print('6. Authorized command chats')
    allowed = telegram_security.allowed_command_chats()
    print(f'  note {sorted(allowed) if allowed else "none — add TELEGRAM_COMMAND_CHAT_IDS"}')
    print('       Commands only reply in these chats; anything else is silently')
    print('       ignored by design (except /whoami and /chatid, which always answer).')

    problems += _probe_app(os.getenv('PUBLIC_BASE_URL', ''), telegram_security.configured_secret())

    if args.send_test and alert:
        print('7. Test delivery')
        status, body = _call(token, 'sendMessage', chat_id=alert,
                             text='✅ telegram_doctor: test message')
        if status == 200 and body and body.get('ok'):
            print('  ok   Telegram accepted a message for the alert chat.')
        else:
            problems += 1
            print(f'  FAIL {_describe_failure(status, body)}')

    print()
    if problems:
        print(f'{problems} problem(s) found. Fix them in order: they usually chain.')
        return 1
    print('Telegram side looks correctly configured.')
    print('If the bot still ignores you, check the deployment log for lines beginning')
    print('"Telegram webhook rejected" or "Telegram rejected delivery" and confirm the')
    print('app is running (open /health).')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

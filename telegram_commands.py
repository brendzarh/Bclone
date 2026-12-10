from __future__ import annotations

import re

# Single source of truth for the bot's command menu and the /help reply.
# Each entry is (command, menu description, help line). Keep the command names
# in sync with the handlers in app.py; tests check the menu's structure.
COMMANDS: tuple[tuple[str, str, str], ...] = (
    ('start', 'Show the command list', '/start or /help — show this command list'),
    ('latest', 'Latest inbound SMS', '/latest [limit] — latest inbound SMS'),
    ('recent', 'Messages for one number', '/recent <number> [limit] — messages for one number'),
    ('numbers', 'Numbers that received SMS', '/numbers — numbers that received SMS'),
    ('mynumbers', 'Configured Telnyx numbers', '/mynumbers — configured Telnyx numbers'),
    ('available', 'Search Telnyx SMS numbers', '/available [country] [area] [limit] — search Telnyx SMS numbers'),
    ('syncsms', 'Pull recent inbound SMS from Telnyx', '/syncsms [limit] — pull recent inbound SMS from your Telnyx accounts'),
    ('importrecordings', 'Import programmable call recordings', '/importrecordings [limit] — deliberately import programmable call recordings'),
    ('retryaudio', 'Retry unconfirmed or failed audio', '/retryaudio confirm — retry unconfirmed/failed audio (may duplicate)'),
    ('testalert', 'Send a Telegram test alert', '/testalert — send a Telegram test alert'),
    ('status', 'Configuration and diagnostics', '/status — configuration and pending-alert diagnostics'),
    ('whoami', 'Your Telegram user ID', '/whoami — your Telegram user id'),
    ('chatid', 'This chat or group ID', '/chatid — this chat/group id'),
)

# Telegram Bot API limits for setMyCommands.
_COMMAND_PATTERN = re.compile(r'^[a-z0-9_]{1,32}$')
DESCRIPTION_MIN = 3
DESCRIPTION_MAX = 256


def menu() -> list[dict[str, str]]:
    """Return the payload Telegram's setMyCommands expects.

    Raises ValueError for an invalid local definition so a malformed menu is
    never sent to Telegram.
    """
    return validate([(command, description) for command, description, _ in COMMANDS])


def validate(commands: list[tuple[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    result: list[dict[str, str]] = []
    for command, description in commands:
        if not isinstance(command, str) or not _COMMAND_PATTERN.fullmatch(command):
            raise ValueError('Command names must be 1–32 lowercase letters, digits or underscores.')
        if command in seen:
            raise ValueError(f'Duplicate command: {command}')
        if not isinstance(description, str) or '\n' in description or '\r' in description:
            raise ValueError(f'Command {command} must have a single-line description.')
        if not DESCRIPTION_MIN <= len(description) <= DESCRIPTION_MAX:
            raise ValueError(f'Command {command} description must be {DESCRIPTION_MIN}–{DESCRIPTION_MAX} characters.')
        seen.add(command)
        result.append({'command': command, 'description': description})
    if not result:
        raise ValueError('At least one command is required.')
    return result


def help_text() -> str:
    """Lines used by the /start and /help replies."""
    return '\n'.join(f'• {line}' for _, _, line in COMMANDS)

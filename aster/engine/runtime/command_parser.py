from __future__ import annotations

import shlex

from aster.engine.models.command import Command


class CommandParser:
    def is_command(self, text: str) -> bool:
        return text.strip().startswith('/')

    def parse(self, text: str) -> Command:
        raw = text.strip()
        if not raw.startswith('/'):
            raise ValueError('Not a command.')
        tokens = shlex.split(raw)
        if not tokens:
            raise ValueError('Empty command.')
        name = tokens[0][1:].strip().lower()
        if not name:
            raise ValueError('Missing command name.')
        return Command(raw=raw, name=name, args=tokens[1:])

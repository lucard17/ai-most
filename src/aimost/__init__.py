"""ai-most: a bridge between agent sessions (Claude Code, Codex) and a Mattermost server."""

__version__ = "0.2.20"

from . import winexec as _winexec

_winexec.install()   # Windows: start ``claude.cmd`` for ``claude`` and ``#!`` scripts under Git Bash; POSIX: nothing

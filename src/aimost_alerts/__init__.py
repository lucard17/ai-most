"""Built-in optional plugin ``alerts`` (alerts spec): an Alertmanager webhook → chat threads.

Off unless enabled: ``AIMOST_PLUGINS=alerts`` where the edge runs (or ``PLUGINS=alerts``). The edge then reads
``EDGE_ALERTS_SECRET`` (the webhook's Bearer token; without it the plugin is off), ``EDGE_ALERTS_BOT_TOKEN`` (the token
of the role's bot that posts — or ``EDGE_ALERTS_BOT_TOKEN_FILE``), ``EDGE_ALERTS_FILE`` (a JSON file
``{"channel": "<name>", "threads": {"<topic>": "<root post id>"}}``), optionally ``EDGE_ALERTS_ROLE`` (the role the bot
belongs to; its name goes into the post's ``agent`` prop), ``EDGE_ALERTS_STATE`` (the state file,
``<edge data dir>/alerts-state.json``), ``EDGE_ALERTS_TTL_D`` (3 days), ``EDGE_ALERTS_KEEP_D`` (30 days),
``EDGE_ALERTS_DEFAULT_TOPIC`` (``db-state``).

``POST /alerts`` with the Bearer token and the Alertmanager webhook body: one line per alert goes into the thread of
its topic; see :mod:`aimost_alerts.webhook`.
"""

from __future__ import annotations

NAME = "alerts"
VERSION = "0.1.0"
KINDS = ()


def register(reg) -> None:
    from . import webhook
    reg.edge_route(webhook.ROUTE, webhook.incoming)
    reg.startup(webhook.check)

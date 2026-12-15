# SPDX-License-Identifier: MIT
"""Build compact Slack Block Kit attachments and Discord embeds."""

import json
from collections.abc import Mapping
from dataclasses import dataclass

from notify import context, fields

_SLACK_SECTION_SIZE = 10
_DISCORD_CUSTOM_LIMIT = 22  # Three of the 25 slots are reserved for context.


@dataclass(frozen=True)
class Notification:
    """Validated inputs and workflow context for one action invocation."""

    title: str
    color: str
    message: str
    custom: list[tuple[str, str]]
    run: context.Context


def _markdown(text: str) -> dict[str, str]:
    """Build a Slack markdown text element."""
    return {"type": "mrkdwn", "text": text}


def _slack(note: Notification) -> dict[str, object]:
    """Group custom fields before the final workflow context block."""
    blocks: list[dict[str, object]] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": note.title, "emoji": True},
        }
    ]
    if note.message:
        blocks.append({"type": "section", "text": _markdown(note.message)})
    for start in range(0, len(note.custom), _SLACK_SECTION_SIZE):
        chunk = note.custom[start : start + _SLACK_SECTION_SIZE]
        blocks.append(
            {
                "type": "section",
                "fields": [_markdown(f"*{key}*\n{value}") for key, value in chunk],
            }
        )
    run = note.run
    link = f"<{run.run_url}|{run.repo}> • `{run.ref}` • by {run.actor}"
    blocks.append({"type": "context", "elements": [_markdown(link)]})
    return {"attachments": [{"color": note.color, "blocks": blocks}]}


def _discord(note: Notification) -> dict[str, object]:
    """Append the three inline context fields and link the title to the run."""
    run = note.run
    pairs = note.custom + [
        ("Repository", run.repo),
        ("Ref", run.ref),
        ("Actor", run.actor),
    ]
    embed: dict[str, object] = {
        "title": note.title,
        "url": run.run_url,
        "color": int(note.color[1:], 16),
        "fields": [
            {"name": name, "value": value, "inline": True} for name, value in pairs
        ],
    }
    if note.message:
        embed["description"] = note.message
    return {"embeds": [embed]}


def build(platform: str, env: Mapping[str, str]) -> str:
    """Validate action inputs and encode a webhook body as compact UTF-8 JSON."""
    for required in ("STATUS", "TITLE"):
        if not env.get(required):
            raise ValueError(f"{required} is required")
    color, emoji = context.style(env["STATUS"])
    custom = fields.parse(env.get("FIELDS", ""))
    if platform == "discord" and len(custom) > _DISCORD_CUSTOM_LIMIT:
        raise ValueError(
            f"too many fields for Discord ({len(custom)} > {_DISCORD_CUSTOM_LIMIT}; "
            "3 context fields are auto-added and Discord caps embeds at 25 fields)"
        )
    note = Notification(
        title=f"{emoji} {env['TITLE']}",
        color=color,
        message=env.get("MESSAGE", ""),
        custom=custom,
        run=context.from_env(env),
    )
    body = {"slack": _slack, "discord": _discord}[platform](note)
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))

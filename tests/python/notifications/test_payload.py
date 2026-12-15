# SPDX-License-Identifier: MIT
"""Exercise the former context, fields and payload library contracts."""

import json
from types import ModuleType

import pytest
from assertpy import assert_that

RUN_URL = "https://github.com/test-org/test-repo/actions/runs/12345"


@pytest.mark.parametrize(
    ("status", "color", "emoji"),
    [
        ("success", "#2da44e", "✅"),
        ("failure", "#cf222e", "❌"),
        ("cancelled", "#d4a72c", "🚫"),
    ],
)
def test_status(
    cli: ModuleType,
    inputs: dict[str, str],
    status: str,
    color: str,
    emoji: str,
) -> None:
    """Supported statuses share emoji and map to hex and decimal colors."""
    inputs["STATUS"] = status
    slack = json.loads(cli.payload.build(platform="slack", env=inputs))
    discord = json.loads(cli.payload.build(platform="discord", env=inputs))
    card = slack["attachments"][0]
    embed = discord["embeds"][0]
    assert_that(card["color"]).is_equal_to(color)
    assert_that(embed["color"]).is_equal_to(int(color[1:], 16))
    assert_that(card["blocks"][0]["text"]["text"]).is_equal_to(f"{emoji} Build")
    assert_that(embed["title"]).is_equal_to(f"{emoji} Build")
    assert_that(embed["url"]).is_equal_to(RUN_URL)


@pytest.mark.parametrize("platform", ["slack", "discord"])
def test_invalid_status(cli: ModuleType, inputs: dict[str, str], platform: str) -> None:
    """Both builders reject an unknown status before rendering."""
    inputs["STATUS"] = "bogus"
    with pytest.raises(ValueError, match="invalid status 'bogus'"):
        cli.payload.build(platform=platform, env=inputs)


def test_run(cli: ModuleType, inputs: dict[str, str]) -> None:
    """Resolve the default server, workflow metadata and short ref."""
    inputs.update(GITHUB_WORKFLOW="CI", GITHUB_SHA="abc")
    run = cli.payload.context.from_env(inputs)
    assert_that((run.repo, run.run_url, run.ref, run.actor)).is_equal_to(
        ("test-org/test-repo", RUN_URL, "main", "test-user")
    )
    assert_that((run.workflow, run.sha)).is_equal_to(("CI", "abc"))


@pytest.mark.parametrize("name", ["GITHUB_RUN_ID", "GITHUB_REPOSITORY"])
def test_missing_context(cli: ModuleType, inputs: dict[str, str], name: str) -> None:
    """A missing repository or run ID prevents a broken run link."""
    del inputs[name]
    with pytest.raises(ValueError, match="GITHUB_REPOSITORY and GITHUB_RUN_ID"):
        cli.payload.context.from_env(inputs)


@pytest.mark.parametrize(
    ("raw", "pairs"),
    [
        ("", []),
        ("  \n\t\n", []),
        ("Env=prod\nVersion=1", [("Env", "prod"), ("Version", "1")]),
        ("Env: prod\nVersion: 1", [("Env", "prod"), ("Version", "1")]),
        ("- Env=prod\n- Tag: v1", [("Env", "prod"), ("Tag", "v1")]),
        ("Query: a=b\nExpr=x:y", [("Query", "a=b"), ("Expr", "x:y")]),
        ("# note\nQuery=a=b\n\nRef=main", [("Query", "a=b"), ("Ref", "main")]),
        ("  Env =  prod  ", [("Env", "prod")]),
        ('Note=say "hi"', [("Note", 'say "hi"')]),
        ("Env=\r\nEnv=prod", [("Env", ""), ("Env", "prod")]),
    ],
)
def test_fields(cli: ModuleType, raw: str, pairs: list[tuple[str, str]]) -> None:
    """Parse ordered fields without losing separators, quotes or empty values."""
    assert_that(cli.payload.fields.parse(raw)).is_equal_to(pairs)


@pytest.mark.parametrize(
    ("raw", "error"), [("oops", "invalid fields line"), ("=value", "empty key")]
)
def test_bad_fields(cli: ModuleType, raw: str, error: str) -> None:
    """Malformed lines fail even when preceded by valid fields."""
    with pytest.raises(ValueError, match=error):
        cli.payload.fields.parse(f"ok=yes\n{raw}")


@pytest.mark.parametrize("message", ["", "All green"])
def test_optional_message(
    cli: ModuleType, inputs: dict[str, str], message: str
) -> None:
    """Only nonempty messages produce a markdown section or description."""
    inputs["MESSAGE"] = message
    blocks = json.loads(cli.payload.build(platform="slack", env=inputs))["attachments"][
        0
    ]["blocks"]
    embed = json.loads(cli.payload.build(platform="discord", env=inputs))["embeds"][0]
    if message:
        assert_that(blocks[1]).is_equal_to(
            {"type": "section", "text": {"type": "mrkdwn", "text": message}}
        )
        assert_that(embed["description"]).is_equal_to(message)
    else:
        assert_that([block["type"] for block in blocks]).is_equal_to(
            ["header", "context"]
        )
        assert_that(embed).does_not_contain("description")


@pytest.mark.parametrize(("count", "sizes"), [(1, [1]), (10, [10]), (11, [10, 1])])
def test_slack_sections(
    cli: ModuleType, inputs: dict[str, str], count: int, sizes: list[int]
) -> None:
    """Chunk custom markdown fields and keep the context block last."""
    inputs["FIELDS"] = "\n".join(f"k{i}=v" for i in range(count))
    body = json.loads(cli.payload.build(platform="slack", env=inputs))
    blocks = body["attachments"][0]["blocks"]
    assert_that([len(b["fields"]) for b in blocks[1:-1]]).is_equal_to(sizes)
    assert_that(blocks[1]["fields"][0]["text"]).is_equal_to("*k0*\nv")
    assert_that(blocks[-1]["elements"][0]["text"]).is_equal_to(
        f"<{RUN_URL}|test-org/test-repo> • `main` • by test-user"
    )


@pytest.mark.parametrize("count", [1, 22, 23])
def test_discord_fields(cli: ModuleType, inputs: dict[str, str], count: int) -> None:
    """Reserve three inline context fields under Discord's 25-field limit."""
    inputs["FIELDS"] = "\n".join(f"k{i}=v" for i in range(count))
    if count > 22:
        with pytest.raises(ValueError, match="too many fields for Discord"):
            cli.payload.build(platform="discord", env=inputs)
        return
    body = json.loads(cli.payload.build(platform="discord", env=inputs))
    fields = body["embeds"][0]["fields"]
    assert_that(fields).is_length(count + 3)
    assert_that(fields[0]).is_equal_to({"name": "k0", "value": "v", "inline": True})
    assert_that([(f["name"], f["value"]) for f in fields[-3:]]).is_equal_to(
        [("Repository", "test-org/test-repo"), ("Ref", "main"), ("Actor", "test-user")]
    )

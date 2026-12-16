from __future__ import annotations

import io
import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from agent_second_brain import index, mcp
from agent_second_brain import propose as proposals
from agent_second_brain.cli import main
from agent_second_brain.vault import Config, Ignore, chunk, load_config, notes
from agent_second_brain.write import WriteRefused, append

NOTE = """---
title: API
tags: [api]
---
# API notes

Intro with a [[wikilink]].

## Connection pooling

We run pgbouncer in transaction mode. See [[Postgres]].

```
# not a heading
```

## Retries

Use exponential backoff.
"""


@pytest.fixture
def vault(tmp_path: Path) -> Config:
    (tmp_path / "Projects").mkdir()
    (tmp_path / "Projects" / "api.md").write_text(NOTE, encoding="utf-8")
    (tmp_path / "Inbox.md").write_text("# Inbox\n\nhello\n", encoding="utf-8")
    (tmp_path / "Journal").mkdir()
    (tmp_path / "Journal" / "2026-12-13.md").write_text("# Day\n\nsecret pgbouncer diary\n", encoding="utf-8")
    (tmp_path / ".brainignore").write_text("Journal/\n*.private.md\n", encoding="utf-8")
    return Config(vault=tmp_path)


def test_chunker_respects_headings_frontmatter_codefences() -> None:
    chunks = chunk(NOTE, "api")
    assert [c.heading for c in chunks] == ["API notes", "Connection pooling", "Retries"]
    assert "# not a heading" in chunks[1].text and "title: API" not in chunks[0].text
    assert [c.heading for c in chunk("just text", "stem")] == ["stem"]


def test_search_returns_path_heading_snippets(vault: Config) -> None:
    hits = index.search(vault, "pgbouncer transaction mode")
    assert hits[0]["path"] == "Projects/api.md" and hits[0]["heading"] == "Connection pooling"
    assert "pgbouncer" in str(hits[0]["snippet"]) and float(str(hits[0]["score"])) > 0
    assert index.search(vault, "zzzznothing") == []
    assert index.search(vault, "") == []


def test_brainignore_hides_from_search_read_mcp(vault: Config) -> None:
    assert "Journal/2026-12-13.md" not in notes(vault)
    assert all(h["path"] != "Journal/2026-12-13.md" for h in index.search(vault, "diary"))
    with pytest.raises(WriteRefused):
        mcp.read_section(vault, "Journal/2026-12-13.md", None)
    text, err = mcp.call(vault, "append", {"text": "x", "note": "Journal/2026-12-13.md"})
    assert err and "hidden by .brainignore" in text
    ig = Ignore(vault.vault)
    assert ig.hidden("a/b/x.private.md") and ig.hidden(".git/config") and not ig.hidden("Projects/api.md")


def test_index_cache_invalidates_on_mtime(vault: Config) -> None:
    index.search(vault, "backoff")
    first = (vault.vault / ".agent-brain" / "index.json").stat().st_mtime_ns
    index.search(vault, "backoff")
    assert (vault.vault / ".agent-brain" / "index.json").stat().st_mtime_ns == first
    p = vault.vault / "Projects" / "api.md"
    p.write_text(NOTE + "\n## New\n\nquokka facts\n", encoding="utf-8")
    os.utime(p, ns=(time.time_ns() + 5_000_000_000,) * 2)
    assert index.search(vault, "quokka")[0]["heading"] == "New"
    p.unlink()
    assert index.search(vault, "quokka") == []


def test_append_snapshots_before_write_and_attributes(vault: Config) -> None:
    rel, entry = append(
        vault,
        "Decided: pgbouncer in transaction mode",
        source="agent",
        note="Projects/api.md",
        session="claude session 1a2b",
        now=datetime(2026, 12, 13, 10, 15),
    )
    assert entry == "- 2026-12-13 10:15 [agent] Decided: pgbouncer in transaction mode (claude session 1a2b)"
    history = list((vault.vault / ".agent-brain" / "history").iterdir())
    assert len(history) == 1 and history[0].read_text(encoding="utf-8") == NOTE
    new = (vault.vault / rel).read_text(encoding="utf-8")
    assert new.startswith(NOTE.rstrip("\n")) and new.rstrip().endswith(entry) and "\n## Log\n" in new
    append(vault, "second", source="user", note=rel, now=datetime(2026, 12, 13, 10, 16))
    lines = (vault.vault / rel).read_text(encoding="utf-8").splitlines()
    assert lines[-2].endswith("(claude session 1a2b)") and lines[-1].endswith("[user] second")
    with pytest.raises(WriteRefused):
        append(vault, "x", source="robot")


def test_append_inserts_before_next_heading_and_keeps_text_frontmatter_crlf(vault: Config) -> None:
    p = vault.vault / "Inbox.md"
    original = "---\r\ntitle: Inbox\r\n---\r\n# Inbox\r\n\r\nSee [[Other]].\r\n\r\n## Log\r\n- old\r\n\r\n## Later\r\n\r\nmore\r\n"
    p.write_bytes(original.encode())
    append(vault, "new entry", source="tool", now=datetime(2026, 12, 13, 9, 0))
    got = p.read_bytes().decode()
    assert "\r\n" in got and "\n" not in got.replace("\r\n", "")
    assert got.replace("- 2026-12-13 09:00 [tool] new entry\r\n", "") == original
    assert got.index("[tool] new entry") < got.index("## Later")


def test_redaction_on_append(vault: Config) -> None:
    _, entry = append(
        vault,
        "key sk\x2dant-api03-abcdefghijklmnopqrstuvwx and https://u:pw12345@host/x and password=hunter2hunter2",
    )
    assert (
        "sk\x2dant" not in entry
        and "pw12345" not in entry
        and "hunter2" not in entry
        and entry.count("[REDACTED]") == 3
    )


def test_append_to_new_daily_note_and_outside_vault(vault: Config) -> None:
    rel, _ = append(vault, "first", note="Daily/2026-12-13.md")
    assert (vault.vault / rel).read_text(encoding="utf-8").startswith("## Log\n- ")
    with pytest.raises(WriteRefused):
        append(vault, "x", note="../outside.md")
    with pytest.raises(WriteRefused):
        append(vault, "x", note="notes.txt")


def test_propose_apply_roundtrip(vault: Config) -> None:
    pid = proposals.propose(
        vault, "Projects/api.md", old="Use exponential backoff.", new="Use exponential backoff with jitter."
    )
    diff = proposals.show(vault, pid)
    assert (
        "-Use exponential backoff." in diff
        and "+Use exponential backoff with jitter." in diff
        and "--- a/Projects/api.md" in diff
    )
    assert (vault.vault / "Projects" / "api.md").read_text(encoding="utf-8") == NOTE
    assert proposals.apply(vault, pid) == "Projects/api.md"
    assert (vault.vault / "Projects" / "api.md").read_text(encoding="utf-8") == NOTE.replace(
        "backoff.", "backoff with jitter."
    )
    assert len(list((vault.vault / ".agent-brain" / "history").iterdir())) == 1
    with pytest.raises(WriteRefused, match="no proposal"):
        proposals.apply(vault, pid)


def test_apply_refuses_if_file_changed(vault: Config) -> None:
    pid = proposals.propose(vault, "Projects/api.md", old="Retries", new="Retrying")
    (vault.vault / "Projects" / "api.md").write_text(NOTE + "extra\n", encoding="utf-8")
    with pytest.raises(WriteRefused, match="changed since"):
        proposals.apply(vault, pid)
    assert "extra" in (vault.vault / "Projects" / "api.md").read_text(encoding="utf-8")


def test_propose_edge_cases_and_crlf(vault: Config) -> None:
    with pytest.raises(WriteRefused, match="exactly once"):
        proposals.propose(vault, "Projects/api.md", old="the", new="x")
    with pytest.raises(WriteRefused, match="does not exist"):
        proposals.propose(vault, "Nope.md", old="a", new="b")
    p = vault.vault / "crlf.md"
    p.write_bytes(b"line one\r\nline two\r\nline three\r\n")
    pid = proposals.propose(vault, "crlf.md", old="line two", new="line 2\nextra")
    proposals.apply(vault, pid)
    assert p.read_bytes() == b"line one\r\nline 2\r\nextra\r\nline three\r\n"


def rpc(cfg: Config, *msgs: dict[str, Any]) -> list[Any]:
    out = io.StringIO()
    mcp.serve(cfg, io.StringIO("".join(json.dumps(m) + "\n" for m in msgs)), out)
    return [json.loads(x) for x in out.getvalue().splitlines()]


def test_mcp_has_no_apply_tool_and_transcript(vault: Config) -> None:
    r = rpc(
        vault,
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search", "arguments": {"query": "pgbouncer"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "propose_edit",
                "arguments": {"path": "Projects/api.md", "old": "Retries", "new": "Retry"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "apply", "arguments": {"id": "p-1"}},
        },
        {"jsonrpc": "2.0", "id": 6, "method": "ping"},
    )
    assert [x["id"] for x in r] == [1, 2, 3, 4, 5, 6]
    names = [t["name"] for t in r[1]["result"]["tools"]]
    assert names == ["search", "read_section", "append", "propose_edit"] and not any(
        "apply" in n for n in names
    )
    assert r[2]["result"]["content"][0]["text"].startswith("Projects/api.md#Connection pooling")
    assert "proposal p-" in r[3]["result"]["content"][0]["text"]
    assert r[4]["error"]["code"] == -32602
    assert (vault.vault / "Projects" / "api.md").read_text(encoding="utf-8") == NOTE


def test_mcp_read_append_and_errors(vault: Config) -> None:
    r = rpc(
        vault,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "read_section", "arguments": {"path": "Projects/api.md#Retries"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "append", "arguments": {"text": "from agent"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "read_section", "arguments": {"path": "Projects/api.md", "heading": "Nope"}},
        },
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "search", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 5, "method": "nope"},
    )
    assert (
        "exponential" in r[0]["result"]["content"][0]["text"]
        and "Connection" not in r[0]["result"]["content"][0]["text"]
    )
    assert "[agent] from agent" in (vault.vault / "Inbox.md").read_text(encoding="utf-8")
    assert r[2]["result"]["isError"] is True and "headings:" in r[2]["result"]["content"][0]["text"]
    assert r[3]["result"]["content"][0]["text"] == "no results"
    assert r[4]["error"]["code"] == -32601
    assert (mcp.handle(vault, [1]) or {})["error"]["code"] == -32600


def test_large_vault_search_under_1s(tmp_path: Path) -> None:
    for i in range(10_000):
        d = tmp_path / f"f{i % 50}"
        d.mkdir(exist_ok=True)
        (d / f"n{i}.md").write_text(
            f"# Note {i}\n\nword{i % 97} alpha beta gamma delta topic{i % 13}\n\n## Part\n\nuniqueterm{i} more text here\n",
            encoding="utf-8",
        )
    cfg = Config(vault=tmp_path)
    cold = time.perf_counter()
    index.search(cfg, "uniqueterm4242")
    cold = time.perf_counter() - cold
    warm = time.perf_counter()
    hits = index.search(cfg, "uniqueterm4242")
    warm = time.perf_counter() - warm
    assert hits[0]["path"] == "f42/n4242.md" and warm < 1.0, (cold, warm)


def test_cli_end_to_end(
    vault: Config, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(vault.vault)
    v = ["--vault", str(vault.vault)]
    assert main([*v, "init", "--agent", "claude"]) == 0
    out = capsys.readouterr().out
    assert "CLAUDE.md" in out and (vault.vault / ".agent-brain.toml").exists()
    assert main([*v, "search", "pgbouncer", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["heading"] == "Connection pooling"
    assert main([*v, "search", "zzzz"]) == 1
    capsys.readouterr()
    assert main([*v, "add", "remember this", "--source", "agent"]) == 0
    assert main([*v, "log"]) == 0 and "[agent] remember this" in capsys.readouterr().out
    assert main([*v, "read", "Projects/api.md#Retries"]) == 0 and "exponential" in capsys.readouterr().out
    assert main([*v, "propose", "Projects/api.md", "--old", "Retries", "--new", "Retry"]) == 0
    pid = capsys.readouterr().out.split("proposal ")[1].split(".")[0]
    assert main([*v, "apply", pid]) == 0
    assert main([*v, "apply", pid]) == 1
    assert main([*v, "add", "x", "--note", "../out.md"]) == 1
    assert main(["--vault", str(vault.vault / "missing"), "search", "x"]) == 2


def test_config_loading(tmp_path: Path) -> None:
    (tmp_path / "v").mkdir()
    (tmp_path / ".agent-brain.toml").write_text(
        'vault = "v"\ngit_commit = true\nmax_read_chars = 50\n', encoding="utf-8"
    )
    cfg = load_config(tmp_path)
    assert cfg.vault == (tmp_path / "v").resolve() and cfg.git_commit and cfg.max_read_chars == 50
    (tmp_path / ".agent-brain.toml").write_text('git_commit = "yes"\n', encoding="utf-8")
    from agent_second_brain.vault import ConfigError

    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_git_commit_when_vault_is_a_repo(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    cfg = Config(vault=tmp_path, git_commit=True)
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@e.x",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@e.x",
    }
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        append(cfg, "committed entry")
    finally:
        for k, v in old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    log = subprocess.run(
        ["git", "-C", str(tmp_path), "log", "--oneline"], capture_output=True, text=True
    ).stdout
    assert "brain: committed entry" in log

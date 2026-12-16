"""Stdio MCP server with four tools. There is deliberately no apply tool: only the user applies a proposal."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from . import __version__
from .index import search
from .propose import propose
from .vault import Config, Ignore, chunk
from .write import WriteRefused, append

VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]

TOOLS: list[dict[str, Any]] = [
    {
        "name": "search",
        "description": "Search the notes. Returns path, heading, score and a snippet per hit.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
            },
            "required": ["query"],
        },
    },
    {
        "name": "read_section",
        "description": "Read one section of a note by path and heading.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "heading": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "append",
        "description": "Append one dated, attributed line under '## Log' in a note. Existing text is never changed.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "note": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "propose_edit",
        "description": "Propose replacing exact text in a note. The user reviews the diff and applies it; you cannot.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}},
            "required": ["path", "old", "new"],
        },
    },
]


def read_section(cfg: Config, path: str, heading: str | None) -> str:
    rel = path.split("#", 1)[0]
    if heading is None and "#" in path:
        heading = path.split("#", 1)[1]
    target = (cfg.vault / rel).resolve()
    try:
        norm = target.relative_to(cfg.vault).as_posix()
    except ValueError as exc:
        raise WriteRefused("path is outside the vault") from exc
    if Ignore(cfg.vault).hidden(norm) or not target.is_file():
        raise WriteRefused(f"no readable note {norm}")
    chunks = chunk(target.read_text(encoding="utf-8", errors="replace"), target.stem)
    if heading is None:
        pick = chunks
    else:
        pick = [c for c in chunks if c.heading.lower() == heading.lower()]
        if not pick:
            raise WriteRefused(
                f"no heading '{heading}' in {norm}; headings: {', '.join(c.heading for c in chunks)}"
            )
    text = "\n\n".join(c.text for c in pick)
    return text[: cfg.max_read_chars] + ("\n…(truncated)" if len(text) > cfg.max_read_chars else "")


def call(cfg: Config, name: str, args: dict[str, Any]) -> tuple[str, bool]:
    try:
        if name == "search":
            hits = search(cfg, str(args.get("query", "")), int(args.get("limit", 8)))
            return (
                "\n".join(f'{h["path"]}#{h["heading"]}  {h["score"]}  "{h["snippet"]}"' for h in hits)
                or "no results"
            ), False
        if name == "read_section":
            return read_section(cfg, str(args["path"]), args.get("heading")), False
        if name == "append":
            rel, entry = append(cfg, str(args["text"]), source="agent", note=args.get("note"))
            return f"appended to {rel}: {entry}", False
        if name == "propose_edit":
            pid = propose(cfg, str(args["path"]), old=str(args["old"]), new=str(args["new"]), source="agent")
            return (
                f"proposal {pid} saved. Ask the user to review it and run: agent-second-brain apply {pid}",
                False,
            )
    except (WriteRefused, KeyError, ValueError) as exc:
        return f"error: {exc}" if not isinstance(exc, KeyError) else f"error: missing argument {exc}", True
    raise KeyError(name)


def handle(cfg: Config, msg: Any) -> dict[str, Any] | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return {
            "jsonrpc": "2.0",
            "id": msg.get("id") if isinstance(msg, dict) else None,
            "error": {"code": -32600, "message": "Invalid Request"},
        }
    if "id" not in msg:
        return None
    rid, method, params = msg["id"], msg["method"], msg.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "agent-second-brain", "version": __version__},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        if name not in {t["name"] for t in TOOLS}:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "error": {"code": -32602, "message": f"Unknown tool: {name}"},
            }
        text, is_error = call(cfg, str(name), params.get("arguments") or {})
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "content": [{"type": "text", "text": text}],
                **({"isError": True} if is_error else {}),
            },
        }
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve(cfg: Config, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    for line in stdin:
        if not line.strip():
            continue
        try:
            reply = handle(cfg, json.loads(line))
        except json.JSONDecodeError as exc:
            reply = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()

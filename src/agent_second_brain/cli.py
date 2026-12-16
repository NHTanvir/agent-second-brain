"""agent-second-brain: init, add, search, read, propose, apply, log, serve --mcp."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import mcp
from . import propose as proposals
from .index import search
from .snippets import SNIPPETS
from .vault import CONFIG, ConfigError, load_config
from .write import WriteRefused, append


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agent-second-brain", description=__doc__)
    p.add_argument(
        "--vault", type=Path, help="vault folder (default: from .agent-brain.toml, else the current folder)"
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init", help="create .agent-brain.toml and .brainignore, print agent instructions")
    i.add_argument("--agent", choices=sorted(SNIPPETS))
    a = sub.add_parser("add", help="append a dated, attributed line under '## Log'")
    a.add_argument("text")
    a.add_argument("--note")
    a.add_argument("--daily", action="store_true", help="use today's daily note")
    a.add_argument("--source", choices=["user", "agent", "tool"], default="user")
    a.add_argument("--session")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("-n", type=int, default=8)
    s.add_argument("--json", action="store_true")
    r = sub.add_parser("read", help="read one section: path#heading")
    r.add_argument("target")
    pr = sub.add_parser("propose", help="propose an edit; prints the diff")
    pr.add_argument("path")
    pr.add_argument("--old")
    pr.add_argument("--new")
    pr.add_argument("--from-file", type=Path, help="full new content of the note")
    ap = sub.add_parser("apply", help="apply a proposal (user only; refuses if the note changed)")
    ap.add_argument("id")
    lg = sub.add_parser("log", help="show recent log entries")
    lg.add_argument("-n", type=int, default=20)
    lg.add_argument("--note")
    sv = sub.add_parser("serve", help="stdio MCP server")
    sv.add_argument("--mcp", action="store_true", required=True)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        cfg = load_config(Path.cwd(), args.vault.resolve() if args.vault else None)
        if args.cmd == "init":
            cfgfile = cfg.vault / CONFIG
            if not cfgfile.exists():
                cfgfile.write_text(
                    f'vault = "{cfg.vault.as_posix()}"\ndefault_note = "Inbox.md"\ndaily_folder = "Daily"\ngit_commit = false\nmax_read_chars = 6000\n',
                    encoding="utf-8",
                )
            ignore = cfg.vault / ".brainignore"
            if not ignore.exists():
                ignore.write_text(
                    "# Hidden from search, read and MCP (gitignore syntax)\nJournal/\nPrivate/\n",
                    encoding="utf-8",
                )
            print(f"vault: {cfg.vault}\n{CONFIG} and .brainignore are in place.")
            print(
                SNIPPETS[args.agent]
                if args.agent
                else "Run with --agent claude|codex|gemini for agent instructions."
            )
            return 0
        if args.cmd == "add":
            note = args.note
            if args.daily:
                from datetime import date

                note = f"{cfg.daily_folder}/{date.today().isoformat()}.md"
            rel, entry = append(cfg, args.text, source=args.source, note=note, session=args.session)
            print(f"{rel}: {entry}")
            return 0
        if args.cmd == "search":
            hits = search(cfg, args.query, args.n)
            if args.json:
                print(json.dumps(hits))
            else:
                for h in hits:
                    print(f'{h["path"]}#{h["heading"]}  {h["score"]}  "{h["snippet"]}"')
            return 0 if hits else 1
        if args.cmd == "read":
            path, _, heading = args.target.partition("#")
            print(mcp.read_section(cfg, path, heading or None))
            return 0
        if args.cmd == "propose":
            new_content = args.from_file.read_text(encoding="utf-8") if args.from_file else None
            pid = proposals.propose(cfg, args.path, args.old, args.new, new_content, source="user")
            print(proposals.show(cfg, pid), end="")
            print(f"\nproposal {pid}. Apply with: agent-second-brain apply {pid}")
            return 0
        if args.cmd == "apply":
            print(f"applied {args.id} to {proposals.apply(cfg, args.id)}")
            return 0
        if args.cmd == "log":
            note = cfg.vault / (args.note or cfg.default_note)
            lines = (
                [
                    ln
                    for ln in note.read_text(encoding="utf-8").splitlines()
                    if re.match(r"- \d{4}-\d\d-\d\d \d\d:\d\d \[(user|agent|tool)\]", ln)
                ]
                if note.exists()
                else []
            )
            print("\n".join(lines[-args.n :]) or "no entries")
            return 0
        mcp.serve(cfg)
        return 0
    except (ConfigError, WriteRefused, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1 if isinstance(exc, WriteRefused) else 2

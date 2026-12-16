"""Append-only writes. Every write snapshots the file first; existing text is never changed."""

from __future__ import annotations

import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from .redact import redact
from .vault import Config, Ignore


class WriteRefused(Exception):
    """The target is outside the vault or hidden by .brainignore."""


def resolve(cfg: Config, rel: str) -> tuple[Path, str]:
    target = (cfg.vault / rel).resolve()
    try:
        norm = target.relative_to(cfg.vault).as_posix()
    except ValueError as exc:
        raise WriteRefused(f"{rel} is outside the vault") from exc
    if Ignore(cfg.vault).hidden(norm):
        raise WriteRefused(f"{norm} is hidden by .brainignore")
    if target.suffix != ".md":
        raise WriteRefused("only .md notes can be used")
    return target, norm


def snapshot(cfg: Config, rel: str) -> Path | None:
    src = cfg.vault / rel
    if not src.is_file():
        return None
    dest = (
        cfg.vault
        / ".agent-brain"
        / "history"
        / f"{rel.replace('/', '__')}.{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.md"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return dest


def git_commit(cfg: Config, rel: str, message: str) -> None:
    if cfg.git_commit and (cfg.vault / ".git").exists():

        def run(*a: str) -> None:
            subprocess.run(["git", "-C", str(cfg.vault), *a], capture_output=True)

        run("add", "--", rel)
        run("commit", "-q", "-m", message, "--", rel)


def append(
    cfg: Config,
    text: str,
    source: str = "user",
    note: str | None = None,
    session: str | None = None,
    now: datetime | None = None,
) -> tuple[str, str]:
    """Add one entry under `## Log` (created if missing). Returns (note path, entry line)."""
    if source not in {"user", "agent", "tool"}:
        raise WriteRefused("source must be user, agent or tool")
    when = now or datetime.now()
    rel = note or cfg.default_note
    target, norm = resolve(cfg, rel)
    clean = " ".join(redact(text).split())
    if not clean:
        raise WriteRefused("nothing to write")
    entry = f"- {when.strftime('%Y-%m-%d %H:%M')} [{source}] {clean}" + (f" ({session})" if session else "")
    raw = target.read_bytes().decode("utf-8") if target.exists() else ""
    eol = "\r\n" if raw.count("\r\n") > raw.count("\n") - raw.count("\r\n") and "\r\n" in raw else "\n"
    snapshot(cfg, norm)
    lines = raw.split(eol) if raw else []
    log_at = next((i for i, ln in enumerate(lines) if re.fullmatch(r"##\s+Log\s*", ln)), None)
    if log_at is None:
        base = "" if not raw else (raw if raw.endswith(eol) else raw + eol) + eol
        new = f"{base}## Log{eol}{entry}{eol}"
    else:
        end = next((i for i in range(log_at + 1, len(lines)) if re.match(r"#{1,2}\s", lines[i])), len(lines))
        while end > log_at + 1 and lines[end - 1].strip() == "":
            end -= 1
        before = lines[:end]
        after = lines[end:]
        new = eol.join([*before, entry, *after])
        if not new.endswith(eol):
            new += eol
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(new.encode("utf-8"))
    git_commit(cfg, norm, f"brain: {clean[:60]}")
    return norm, entry

"""Edits to existing text are proposals: a unified diff, applied only by the user, only if the file is unchanged."""

from __future__ import annotations

import difflib
import hashlib
import json
import uuid
from datetime import datetime
from pathlib import Path

from .redact import redact
from .vault import Config
from .write import WriteRefused, git_commit, resolve, snapshot


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def proposals_dir(cfg: Config) -> Path:
    return cfg.vault / ".agent-brain" / "proposals"


def propose(
    cfg: Config,
    rel: str,
    old: str | None = None,
    new: str | None = None,
    new_content: str | None = None,
    source: str = "agent",
) -> str:
    target, norm = resolve(cfg, rel)
    if not target.is_file():
        raise WriteRefused(f"{norm} does not exist; use add to create notes")
    raw = target.read_bytes()
    text = raw.decode("utf-8")
    eol = "\r\n" if "\r\n" in text else "\n"
    if new_content is None:
        if old is None or new is None:
            raise WriteRefused("give old and new text, or the full new content")
        old_n, new_n = (
            old.replace("\r\n", "\n").replace("\n", eol),
            redact(new).replace("\r\n", "\n").replace("\n", eol),
        )
        if text.count(old_n) != 1:
            raise WriteRefused(
                f"the text to replace must occur exactly once in {norm} (found {text.count(old_n)})"
            )
        new_content = text.replace(old_n, new_n, 1)
    else:
        new_content = redact(new_content)
    if new_content == text:
        raise WriteRefused("the proposal changes nothing")
    pid = f"p-{uuid.uuid4().hex[:8]}"
    diff = "".join(
        difflib.unified_diff(text.splitlines(True), new_content.splitlines(True), f"a/{norm}", f"b/{norm}")
    )
    folder = proposals_dir(cfg)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{pid}.diff").write_text(diff, encoding="utf-8")
    (folder / f"{pid}.json").write_text(
        json.dumps(
            {
                "path": norm,
                "base_sha256": sha(raw),
                "created": datetime.now().isoformat(timespec="seconds"),
                "source": source,
                "new_content": new_content,
            }
        ),
        encoding="utf-8",
    )
    return pid


def show(cfg: Config, pid: str) -> str:
    return (proposals_dir(cfg) / f"{pid}.diff").read_text(encoding="utf-8")


def apply(cfg: Config, pid: str) -> str:
    meta_file = proposals_dir(cfg) / f"{pid}.json"
    if not meta_file.is_file():
        raise WriteRefused(f"no proposal {pid}")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    target, norm = resolve(cfg, meta["path"])
    current = target.read_bytes() if target.exists() else b""
    if sha(current) != meta["base_sha256"]:
        raise WriteRefused(f"{norm} changed since the proposal was made; propose again")
    snapshot(cfg, norm)
    target.write_bytes(meta["new_content"].encode("utf-8"))
    for ext in (".json", ".diff"):
        (proposals_dir(cfg) / f"{pid}{ext}").rename(proposals_dir(cfg) / f"{pid}{ext}.applied")
    git_commit(cfg, norm, f"brain: apply {pid}")
    return norm

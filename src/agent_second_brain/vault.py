"""Vault config, .brainignore, and a heading-level chunker that respects front matter and code fences."""

from __future__ import annotations

import fnmatch
import tomllib
from dataclasses import dataclass
from pathlib import Path

ALWAYS_HIDDEN = {".agent-brain", ".git", ".obsidian", ".trash"}
CONFIG = ".agent-brain.toml"


@dataclass
class Config:
    vault: Path
    default_note: str = "Inbox.md"
    daily_folder: str = "Daily"
    git_commit: bool = False
    max_read_chars: int = 6000


class ConfigError(Exception):
    """The config file is unreadable or has a bad value."""


def find_config(start: Path) -> Path | None:
    for d in [start, *start.parents]:
        if (d / CONFIG).is_file():
            return d / CONFIG
    return None


def load_config(start: Path, vault: Path | None = None) -> Config:
    path = find_config(start)
    data: dict[str, object] = {}
    base = start
    if path:
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, OSError) as exc:
            raise ConfigError(f"{path}: {exc}") from exc
        base = path.parent
    root = vault or Path(str(data.get("vault", base))).expanduser()
    if not root.is_absolute():
        root = (base / root).resolve()
    if not root.is_dir():
        raise ConfigError(f"vault folder {root} does not exist")
    cfg = Config(vault=root.resolve())
    for key, kind in (
        ("default_note", str),
        ("daily_folder", str),
        ("git_commit", bool),
        ("max_read_chars", int),
    ):
        if key in data:
            if not isinstance(data[key], kind) or isinstance(data[key], bool) != (kind is bool):
                raise ConfigError(f"{CONFIG}: {key} must be a {kind.__name__}")
            setattr(cfg, key, data[key])
    return cfg


class Ignore:
    """gitignore-style rules from .brainignore: `Journal/`, `*.private.md`, `Projects/secret.md`, `!keep.md`."""

    def __init__(self, vault: Path) -> None:
        file = vault / ".brainignore"
        self.rules: list[tuple[str, bool]] = []
        if file.is_file():
            for raw in file.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if line and not line.startswith("#"):
                    self.rules.append((line.lstrip("!"), line.startswith("!")))

    def hidden(self, rel: str) -> bool:
        parts = rel.split("/")
        if any(p in ALWAYS_HIDDEN for p in parts):
            return True
        result = False
        for pattern, negate in self.rules:
            if self._match(pattern, rel, parts):
                result = not negate
        return result

    @staticmethod
    def _match(pattern: str, rel: str, parts: list[str]) -> bool:
        directory = pattern.endswith("/")
        pat = pattern.strip("/")
        if directory:
            if "/" in pat:
                return rel == pat or rel.startswith(pat + "/")
            return pat in parts[:-1] or fnmatch.fnmatch(parts[0], pat) and len(parts) > 1
        if "/" in pat:
            return fnmatch.fnmatch(rel, pat) or rel.startswith(pat + "/")
        return any(fnmatch.fnmatch(p, pat) for p in parts)


def notes(cfg: Config) -> list[str]:
    ignore = Ignore(cfg.vault)
    out = []
    for p in sorted(cfg.vault.rglob("*.md")):
        rel = p.relative_to(cfg.vault).as_posix()
        if p.is_file() and not ignore.hidden(rel):
            out.append(rel)
    return out


@dataclass
class Chunk:
    heading: str
    level: int
    start: int
    end: int
    text: str


def chunk(text: str, title: str = "") -> list[Chunk]:
    """Split by headings. Front matter and fenced code never produce headings."""
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() == "---":
                i = j + 1
                break
    chunks: list[Chunk] = []
    heading, level, start = title, 0, i
    fence = False
    for n in range(i, len(lines)):
        line = lines[n]
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            continue
        if not fence and line.startswith("#"):
            hashes = len(line) - len(line.lstrip("#"))
            if 1 <= hashes <= 6 and line[hashes : hashes + 1] == " ":
                if n > start or chunks or heading != title:
                    chunks.append(Chunk(heading, level, start, n, "\n".join(lines[start:n]).strip("\n")))
                heading, level, start = line[hashes + 1 :].strip(), hashes, n
    chunks.append(Chunk(heading, level, start, len(lines), "\n".join(lines[start:]).strip("\n")))
    return [c for c in chunks if c.text.strip()]

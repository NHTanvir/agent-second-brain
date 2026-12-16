"""BM25 over heading-level chunks, cached per file (mtime, size) in .agent-brain/index.json."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .vault import Config, chunk, notes

K1, B = 1.2, 0.75
TOKEN = re.compile(r"[a-z0-9][a-z0-9_]+")
STOP = {"the", "and", "for", "that", "this", "with", "are", "was", "you", "not", "but", "have", "from"}


def tokens(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP]


def _load(cfg: Config) -> dict[str, Any]:
    try:
        data = json.loads((cfg.vault / ".agent-brain" / "index.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("v") == 1 else {}
    except (OSError, ValueError):
        return {}


def refresh(cfg: Config) -> dict[str, Any]:
    old = _load(cfg).get("files", {})
    files: dict[str, Any] = {}
    changed = False
    for rel in notes(cfg):
        st = (cfg.vault / rel).stat()
        stamp = [st.st_mtime_ns, st.st_size]
        if rel in old and old[rel]["stamp"] == stamp:
            files[rel] = old[rel]
            continue
        changed = True
        text = (cfg.vault / rel).read_text(encoding="utf-8", errors="replace")
        entries = []
        for c in chunk(text, Path(rel).stem):
            tf = Counter(tokens(c.text))
            for t in tokens(c.heading):
                tf[t] += 3
            entries.append(
                {"heading": c.heading, "tf": dict(tf), "n": sum(tf.values()), "text": c.text[:4000]}
            )
        files[rel] = {"stamp": stamp, "chunks": entries}
    if changed or set(old) != set(files):
        target = cfg.vault / ".agent-brain"
        target.mkdir(exist_ok=True)
        tmp = target / "index.json.tmp"
        tmp.write_text(json.dumps({"v": 1, "files": files}), encoding="utf-8")
        tmp.replace(target / "index.json")
    return files


def search(cfg: Config, query: str, k: int = 8) -> list[dict[str, object]]:
    files = refresh(cfg)
    q = tokens(query)
    if not q:
        return []
    chunks = [(rel, c) for rel, f in files.items() for c in f["chunks"]]
    if not chunks:
        return []
    avg = sum(c["n"] for _, c in chunks) / len(chunks) or 1
    df = {t: sum(1 for _, c in chunks if t in c["tf"]) for t in set(q)}
    scored = []
    for rel, c in chunks:
        score = 0.0
        for t in set(q):
            tf = c["tf"].get(t, 0)
            if tf:
                idf = math.log(1 + (len(chunks) - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * c["n"] / avg))
        if score > 0:
            scored.append((score, rel, c))
    scored.sort(key=lambda x: (-x[0], x[1], x[2]["heading"]))
    return [
        {"path": rel, "heading": c["heading"], "score": round(s, 2), "snippet": snippet(c["text"], q)}
        for s, rel, c in scored[:k]
    ]


def snippet(text: str, q: list[str]) -> str:
    flat = " ".join(text.split())
    low = flat.lower()
    at = min((low.find(t) for t in q if low.find(t) != -1), default=0)
    start = max(0, at - 50)
    return ("…" if start else "") + flat[start : start + 140] + ("…" if start + 140 < len(flat) else "")

# agent-second-brain: an AI second brain in Markdown (Obsidian) that never rewrites your notes

```
agent-second-brain init --agent claude       # .agent-brain.toml, .brainignore, agent instructions
agent-second-brain search "pgbouncer" --json # path#heading hits with snippets
agent-second-brain add "Decided: transaction mode" --source agent
```

- **Append-only by default.** `add` writes one dated, attributed line (`- 2026-12-13 10:15 [agent] ...`) under `## Log`, snapshots the note to `.agent-brain/history/` first, and optionally commits (`git_commit = true`). Existing text, `[[wikilinks]]`, front matter and CRLF line endings are untouched.
- **Edits are proposals.** `propose <path> --old ... --new ...` prints a unified diff; only you run `apply <id>`, and it refuses if the note changed since (base sha256). The MCP server has no apply tool.
- **Search first, read one section.** BM25 over heading-level chunks, cached per file (mtime, size): `read "Projects/api.md#Connection pooling"`.
- **Privacy by folder.** `.brainignore` (gitignore syntax) hides folders from search, read, append and MCP. Anything appended is redacted for keys, tokens and URL credentials.
- `serve --mcp`: tools `search`, `read_section`, `append`, `propose_edit`. Config: `.agent-brain.toml` (`vault`, `default_note`, `daily_folder`, `git_commit`, `max_read_chars`).

Exit codes: 0 ok, 1 no results or refused, 2 usage or config error. No LLM calls, no delete command, no embeddings. Tested on Linux; a 10,000-note vault searches in well under a second once indexed.

MIT licensed.

"""Short instructions an agent can follow; printed by `init --agent`, never written into your files."""

COMMON = """Notes live in a Markdown vault. Search before you answer from memory:
  agent-second-brain search "<question>" --json      # path#heading hits with snippets
  agent-second-brain read "<path>#<heading>"         # one section only, not the whole note
Save only when the user asks, or for a decision worth keeping:
  agent-second-brain add "<one line>" --source agent
Never edit existing note text directly. Propose it, and tell the user to review and apply:
  agent-second-brain propose <path> --old "<exact text>" --new "<replacement>"
  (the user runs: agent-second-brain apply <id>)"""

SNIPPETS = {
    "claude": f"Add to CLAUDE.md (by hand):\n\n## Second brain\n{COMMON}\n\nOr register the MCP server: claude mcp add second-brain -- agent-second-brain serve --mcp",
    "codex": f'Add to AGENTS.md (by hand):\n\n## Second brain\n{COMMON}\n\nOr in ~/.codex/config.toml:\n[mcp_servers.second-brain]\ncommand = "agent-second-brain"\nargs = ["serve", "--mcp"]',
    "gemini": f'Add to GEMINI.md (by hand):\n\n## Second brain\n{COMMON}\n\nOr in .gemini/settings.json:\n{{"mcpServers": {{"second-brain": {{"command": "agent-second-brain", "args": ["serve", "--mcp"]}}}}}}',
}

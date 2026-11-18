# claude-md

`split_claude_md.py` — the one-off script that moved CLAUDE.md's topic paragraphs
into path-scoped `.claude/rules/` files on 2026-11-18. Input: CLAUDE.md as of
commit 3879e45; it moves paragraphs by line number, so it is **not** safe to
re-run on today's CLAUDE.md. Kept as the record of what moved where.

See `docs/wiki/pages/decisions/ci-gate-and-scoped-agent-rules.md`.

"""CLAUDE.md stays small; topic detail lives in path-scoped .claude/rules/.

On 2026-11-18 CLAUDE.md was 44 KB (~11K tokens) loaded into every session, most
of it about one subsystem at a time. The topic paragraphs moved to rules files
Claude Code loads only when a matching file is read. These tests keep that
shape from eroding one "important" paragraph at a time.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES = sorted((ROOT / ".claude" / "rules").glob("*.md"))

#: 12.5 KB after the split; the headroom is for a sentence, not a subsystem.
CLAUDE_MD_MAX_BYTES = 16_000


def _paths(rule: Path) -> list[str]:
    text = rule.read_text(encoding="utf-8")
    assert text.startswith("---\npaths:\n"), f"{rule.name}: needs a `paths:` frontmatter"
    head = text.split("\n---\n", 1)[0]
    return [line.strip()[2:].strip('"') for line in head.splitlines()
            if line.strip().startswith("- ")]


def test_claude_md_stays_within_its_budget():
    size = len((ROOT / "CLAUDE.md").read_bytes())
    assert size <= CLAUDE_MD_MAX_BYTES, (
        f"CLAUDE.md is {size} bytes (budget {CLAUDE_MD_MAX_BYTES}). Put topic detail in "
        "the matching .claude/rules/ file and keep only rules that hold everywhere here.")


def test_every_rules_file_is_scoped_to_files_that_exist():
    assert RULES, "no .claude/rules/ files"
    for rule in RULES:
        for pattern in _paths(rule):
            assert list(ROOT.glob(pattern)), (
                f"{rule.name}: `{pattern}` matches nothing, so the rule never loads")


def test_claude_md_names_every_rules_file():
    body = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    for rule in RULES:
        assert f".claude/rules/{rule.name}" in body, (
            f"{rule.name} is not listed in CLAUDE.md's 'Where the detail lives' table")

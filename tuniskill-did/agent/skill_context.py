"""
Progressive context harness (AGENTS.md / SKILL.md):
  level 1  skill_catalog()        one line per skill (name + description from the SKILL.md front matter),
                                  always included in the LLM system prompt
  level 2  skill_instructions(n)  full SKILL.md body, loaded only when a node actually needs that skill
"""
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent / "skills"


def _parse(path: Path):
    text = path.read_text(encoding="utf-8")
    _, front, body = text.split("---", 2)
    meta = dict(line.split(":", 1) for line in front.strip().splitlines())
    return {k.strip(): v.strip() for k, v in meta.items()}, body.strip()


def skill_catalog() -> str:
    lines = []
    for path in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        meta, _ = _parse(path)
        lines.append(f"- {meta['name']}: {meta['description']}")
    return "\n".join(lines)


def skill_instructions(name: str) -> str:
    for path in SKILLS_DIR.glob("*/SKILL.md"):
        meta, body = _parse(path)
        if meta["name"] == name:
            return body
    raise KeyError(name)

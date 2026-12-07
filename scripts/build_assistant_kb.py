"""
Regenerates app/assistant_kb/faq.md from the FAQ_ITEMS array in app/static/app.js, so the help assistant
answers from the same text operators see in the Help tab. Run after editing the FAQ:

    python scripts/build_assistant_kb.py
"""
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "app" / "static" / "app.js"
OUT = ROOT / "app" / "assistant_kb" / "faq.md"

ITEM_RE = re.compile(
    r"\{\s*id:\s*'(?P<id>[^']+)',\s*category:\s*'(?P<cat>[^']+)',\s*"
    r"question:\s*'(?P<q>(?:[^'\\]|\\.)*)',\s*answer:\s*`(?P<a>.*?)`\s*\}",
    re.S,
)


def html_to_text(s: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"<i[^>]*aria-hidden[^>]*></i>", "", s)
    s = re.sub(r"</?(b|strong)>", "**", s)
    s = re.sub(r"</?code>", "`", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    return re.sub(r"[ \t]+\n", "\n", re.sub(r"\n[ \t]+", "\n", s)).strip()


def main() -> None:
    text = SRC.read_text(encoding="utf-8")
    start = text.index("const FAQ_ITEMS = [")
    items = list(ITEM_RE.finditer(text, start))
    if not items:
        raise SystemExit("No FAQ items found - has the FAQ_ITEMS format changed?")
    parts = ["# NexusOrchestrator FAQ (generated from the Help tab; do not edit by hand)\n"]
    for m in items:
        q = m.group("q").replace("\\'", "'")
        parts.append(f"## [{m.group('cat')}] {q}\n\n{html_to_text(m.group('a'))}\n")
    OUT.write_text("\n".join(parts), encoding="utf-8")
    print(f"Wrote {len(items)} FAQ entries to {OUT}")


if __name__ == "__main__":
    main()

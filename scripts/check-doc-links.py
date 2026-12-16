"""Check local targets referenced in project Markdown."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"\]\(([^ )]+)\)")


if __name__ == "__main__":
    documents = sorted((*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")))
    missing = []
    for document in documents:
        for target in LINK.findall(document.read_text(encoding="utf-8")):
            url = urlsplit(target)
            if url.scheme or url.netloc or not url.path:
                continue
            if not (document.parent / unquote(url.path)).exists():
                missing.append(f"{document.relative_to(ROOT)} -> {target}")
    if missing:
        raise SystemExit("\n".join(missing))
    print(f"Local targets resolve in {len(documents)} Markdown files.")

#!/usr/bin/env sh
# Builds report.pdf from report.md: pandoc → HTML (print.css) → headless Chromium.
# Needs pandoc, Graphviz (dot) and a Chromium binary (CHROME, default: Playwright's).
set -eu
cd "$(dirname "$0")"
CHROME=${CHROME:-$(ls -d ~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome | tail -1)}
dot -Tsvg architecture.dot -o architecture.svg
dot -Tpng -Gdpi=170 architecture.dot -o architecture.png
pandoc report.md -s --css print.css --embed-resources --resource-path=. -t html5 -o report.html
python3 - <<'PY'
import re
html = open("report.html", encoding="utf-8").read()
widths = {5: [10, 22, 24, 24, 20], 7: [13, 8, 5, 15, 13, 32, 14], 3: [6, 47, 47]}
def fix(m):
    cols = re.findall(r"<col [^>]*/>", m.group(0))
    w = widths.get(len(cols))
    if not w:
        return m.group(0)
    return "<colgroup>" + "".join(f'<col style="width: {x}%" />' for x in w) + "</colgroup>"
html = re.sub(r"<colgroup>.*?</colgroup>", fix, html, flags=re.S)
open("report.html", "w", encoding="utf-8").write(html)
PY
"$CHROME" --headless --no-sandbox --disable-gpu --no-pdf-header-footer --print-to-pdf=report.pdf "file://$PWD/report.html" 2>/dev/null
pdfinfo report.pdf 2>/dev/null | grep Pages || true

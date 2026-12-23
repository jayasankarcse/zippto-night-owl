"""Render report/report.md to report/report.html and report/report.pdf (headless Edge/Chrome).

    python src/build_report.py
"""
from pathlib import Path
import re
import shutil
import subprocess

import markdown

ROOT = Path(__file__).resolve().parents[1]
md = (ROOT / "report" / "report.md").read_text(encoding="utf-8").replace("\\newpage", '<div class="pb"></div>')
# python-markdown needs a blank line before a list and 4-space indents for nested items
lines, prev = [], ""
for line in md.splitlines():
    is_item = re.match(r"^\s*(-|\d+\.) ", line) is not None
    if is_item and prev.strip() and not re.match(r"^\s*(-|\d+\.) ", prev):
        lines.append("")
    if re.match(r"^  (-|\d+\.) ", line):
        line = "  " + line
    lines.append(line)
    prev = line
md = "\n".join(lines)
body = markdown.markdown(md, extensions=["tables", "fenced_code"])
html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Zippto Night Owl report</title>
<style>
@page {{ size: A4; margin: 14mm 14mm; }}
body {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 10pt; line-height: 1.4; color: #191919; max-width: 900px; margin: auto; }}
h1 {{ font-size: 17pt; margin: 0 0 4px; }} h2 {{ font-size: 13pt; border-bottom: 1px solid #ddd; padding-bottom: 2px; margin-top: 18px; }}
table {{ border-collapse: collapse; width: 100%; margin: 6px 0; font-size: 8.8pt; }}
th, td {{ border: 1px solid #ddd; padding: 3px 6px; vertical-align: top; }} th {{ background: #f3f6fa; text-align: left; }}
blockquote {{ background: #fff6e5; border-left: 4px solid #f2a600; margin: 6px 0; padding: 4px 10px; }}
code {{ font-size: 8.5pt; }} pre {{ background: #f6f6f6; padding: 8px; }}
.pb {{ page-break-after: always; }}
</style></head><body>{body}</body></html>"""
out_html = ROOT / "report" / "report.html"
out_html.write_text(html, encoding="utf-8")

browsers = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            shutil.which("chromium") or "", shutil.which("google-chrome") or ""]
exe = next((b for b in browsers if b and Path(b).exists()), None)
if exe:
    subprocess.run([exe, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={ROOT / 'report' / 'report.pdf'}", out_html.as_uri()], check=True, timeout=120)
    print("wrote report/report.pdf")
else:
    print("no headless browser found; open report/report.html and print to PDF")

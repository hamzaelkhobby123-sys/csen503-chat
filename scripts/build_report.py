"""Print docs/report.html to docs/report.pdf with headless Chrome or Edge.

    python scripts/build_report.py

The rubric allows at most 3 A4 pages, single-spaced, 11-12 pt: the script
prints the page count so you can check it.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "report.html"
OUT = ROOT / "docs" / "report.pdf"

CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "google-chrome", "chromium", "chromium-browser", "msedge",
]


def find_browser():
    for c in CANDIDATES:
        if Path(c).exists() or shutil.which(c):
            return c
    return None


def main():
    browser = find_browser()
    if not browser:
        print("Chrome or Edge not found: open docs/report.html and print it to PDF by hand.")
        return 1
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={OUT}", SRC.as_uri()],
                   check=True, capture_output=True, timeout=120)
    pages = len(re.findall(rb"/Type\s*/Page[^s]", OUT.read_bytes()))
    print(f"wrote {OUT.relative_to(ROOT)}: {pages} page(s)" + ("" if pages <= 3 else "  <-- over the 3-page limit"))
    return 0 if pages <= 3 else 1


if __name__ == "__main__":
    sys.exit(main())

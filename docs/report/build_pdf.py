"""Render docs/report/report.html to docs/report/report.pdf with headless Chrome.

    python docs/report/build_pdf.py
    CHROME="C:/Program Files/Google/Chrome/Application/chrome.exe" python docs/report/build_pdf.py

Page size and margins come from the @page rule in the HTML.
"""
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
CANDIDATES = ["google-chrome", "chromium", "chromium-browser", "chrome",
              "/opt/pw-browsers/chromium",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "C:/Program Files/Google/Chrome/Application/chrome.exe"]

chrome = os.getenv("CHROME") or next(
    (c for c in CANDIDATES if shutil.which(c) or Path(c).exists()), None)
if not chrome:
    raise SystemExit("Chrome not found. Set the CHROME environment variable to its path.")
subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                f"--print-to-pdf={HERE / 'report.pdf'}", (HERE / "report.html").as_uri()],
               check=True, capture_output=True)
print("Wrote", HERE / "report.pdf")

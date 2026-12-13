"""הגדרות קבועות של הפרויקט.

AS_OF הוא "היום" של הנתונים הסינתטיים. הוא קבוע כדי שהנתונים, הבדיקות
וההערכה יתנו את אותה תוצאה בכל יום שמריצים אותם.
"""
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUTPUT_DIR = DATA_DIR / "output"

AS_OF = date(2026, 12, 15)

# ספק עם פחות אספקות מזה מסומן "מעט נתונים" והסוכן חייב להסתייג
LOW_DATA_THRESHOLD = 10

DEFAULT_WEIGHTS = {"price": 0.4, "on_time": 0.3, "quality": 0.2, "lead_time": 0.1}

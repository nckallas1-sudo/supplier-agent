# supplier-agent – סוכן AI להערכת ספקים

פרויקט גמר בקורס **מודלי שפה וסוכנים ממוחשבים**, התמחות מערכות מידע, הנדסת תעשייה וניהול, אוניברסיטת אריאל.

## מה הפרויקט עושה
סוכן מבוסס מודל שפה שמסייע בהערכת ספקים: אוסף נתונים על ספקים, מדרג אותם לפי קריטריונים מוגדרים ומסביר את ההמלצה.

## צוות
- נתנאל כהן קלס (@nckallas1-sudo)
- יואב יקותיאל (@YoavYekutiel)

## איך עובדים במאגר
- אין דחיפה ישירה ל-`main`. כל שינוי נכנס דרך branch ו-Pull Request.
- כל PR עובר review של חבר הצוות השני לפני מיזוג.
- מפתחות API נשמרים בקובץ `.env` מקומי בלבד, והוא לא עולה ל-GitHub.

## הרצה
```bash
pip install -r requirements.txt
python data/generate.py        # יוצר מחדש את הנתונים הסינתטיים (seed 42)
cp .env.example .env           # וממלאים את הערכים
python -m pytest -q
```
האפליקציה עצמה תתווסף בהמשך.

## משתני סביבה
| שם | משמעות |
|---|---|
| GROQ_API_KEY | מפתח Groq (מתחיל ב-gsk_) |
| GEMINI_API_KEY | מפתח Google AI Studio (מתחיל ב-AIza) |

המודלים עצמם (ספק, כתובת ושם מודל) מוגדרים ב-`models.json`. החלפת מודל היא בחירה ברשימה, לא שינוי קוד.

## הסוכן וההערכה
```bash
python agent.py "איזה ספק לבחור ל-500 יחידות P-200 עד 1.1.2027?"
python eval/run_eval.py --model groq-llama-3.3-70b
python eval/run_eval.py --model gemini-2.5-flash
```
סט הבדיקה נמצא ב-`eval/questions.json` (30 שאלות: רגילות, מקרי קצה ובלי תשובה), והתוצאות של כל ריצה נשמרות ב-`eval/results/`.

## הכלים
| כלי | מקבל | מחזיר |
|---|---|---|
| get_quotes | item, qty, need_by | הצעות בתוקף, והצעות שנפסלו עם הסיבה |
| get_supplier_kpis | supplier_id, months=12 | אחוז אספקות בזמן c/R עם רווח וילסון 95%, PPM פגומים, מספר אספקות |
| rank_suppliers | item, qty, need_by, weights | דירוג לפי ציון משוקלל S_i = Σ w_j s_ij |
| draft_purchase_order | supplier_id, item, qty, reason | טיוטת הזמנה (רק אחרי אישור המשתמש) |

## נתונים
סינתטיים, נוצרים ב-`data/generate.py`. מקרים שהוכנסו בכוונה: ספק זול שמאחר (S03), ספק עם 3 אספקות בלבד (S07), הצעה שפג תוקפה (S05, P-200), ו-MOQ גדול מהכמות (S08, P-200).

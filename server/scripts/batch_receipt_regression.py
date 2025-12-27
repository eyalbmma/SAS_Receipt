import json
import os
from pathlib import Path

import requests


# ==== הגדרות בסיס ====
# אם ה-API שלך רץ על פורט אחר, עדכן כאן
API_URL = "http://localhost:8000/api/receipts/parse?parse_mode=vision"

# התיקייה עם תמונות הקבלות
FIXTURE_DIR = Path("tests/fixture_receipts")

# התיקייה לשמירת תוצאות ה-JSON
OUT_DIR = Path("tests/batch_results")

# אם ה-API שלך דורש header כלשהו (JWT / טלפון), תוסיף פה
HEADERS = {
 "X-User-Phone": "+972526350902"
 }


def send_receipt(path: Path):
    """שולח קבלה בודדת ל-API ומחזיר את ה-JSON או None במקרה של כשל."""
    print(f"\n=== Sending {path.name} ===")

    files = {
        # שים לב: "files" – אותו שם ש-Turbo Uploader בצד לקוח שולח
        "files": (path.name, open(path, "rb"), "image/jpeg"),
    }

    resp = requests.post(API_URL, headers=HEADERS, files=files)

    try:
        data = resp.json()
    except Exception:
        print(f"[ERROR] {path.name}: status={resp.status_code}, body={resp.text[:300]}")
        return None

    # שמירת JSON גולמי לקובץ
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / f"{path.stem}.json"
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    return data


def summarize_receipt(filename: str, data: dict):
    """מוציא סיכום קצר על הקבלה – לסקריפט בלבד."""
    receipts = data.get("receipts") or []
    if not receipts:
        return {
            "filename": filename,
            "status": "NO_RECEIPTS",
            "items_sum": None,
            "total": None,
            "warnings": [],
            "low_confidence": None,
        }

    r0 = receipts[0]
    items = r0.get("items") or []

    # סכום שורות (line_total) – אם חסר, נתייחס כאפס
    items_sum = 0.0
    for item in items:
        lt = item.get("line_total")
        if isinstance(lt, (int, float)):
            items_sum += float(lt)
        elif isinstance(lt, str):
            try:
                items_sum += float(lt)
            except ValueError:
                pass

    items_sum = round(items_sum, 2)

    total = r0.get("total")
    if total is None:
        total = r0.get("total_amount")

    warnings = r0.get("warnings") or []
    low_conf = r0.get("low_confidence")

    return {
        "filename": filename,
        "status": "OK",
        "items_sum": items_sum,
        "total": total,
        "warnings": warnings,
        "low_confidence": low_conf,
    }


def main():
    if not FIXTURE_DIR.exists():
        print(f"Fixture dir not found: {FIXTURE_DIR.resolve()}")
        return

    summaries = []

    for path in sorted(FIXTURE_DIR.glob("*.*")):
        if not path.is_file():
            continue

        data = send_receipt(path)
        if data is None:
            summaries.append(
                {
                    "filename": path.name,
                    "status": "HTTP_ERROR",
                    "items_sum": None,
                    "total": None,
                    "warnings": [],
                    "low_confidence": None,
                }
            )
            continue

        summary = summarize_receipt(path.name, data)
        summaries.append(summary)

    # הדפסת טבלה מסכמת
    print("\n================= SUMMARY =================")
    for s in summaries:
        print(
            f"{s['filename']:20} "
            f"status={s['status']:12} "
            f"items_sum={str(s['items_sum']):6} "
            f"total={str(s['total']):6} "
            f"warnings={len(s['warnings']):2} "
            f"low_conf={s['low_confidence']}"
        )

    # שמירת הסיכום לקובץ אחד
    summary_path = OUT_DIR / "summary.json"
    with summary_path.open("w", encoding="utf-8") as f:
        json.dump(summaries, f, ensure_ascii=False, indent=2)

    print(f"\nSummary written to: {summary_path.resolve()}")


if __name__ == "__main__":
    main()

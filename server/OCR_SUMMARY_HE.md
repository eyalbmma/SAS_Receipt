# סיכום ניתוח OCR - Receipt Parser Engine

## תשובות לשאלות

### (1) סיכום פונקציות OCR

**זרימת העבודה המלאה:**

```
תמונה מקורית (bytes)
    ↓
preprocess_image() [image_preprocess.py]
    - Grayscale
    - Auto-crop
    - Resize (max 1024px)
    - Contrast +20%
    - Denoise
    - שמירה ל-JPEG + hash
    ↓
extract_ocr_text_from_image_bytes() [ocr_local.py]
    ↓
preprocess_image_bytes() [ocr_local.py]
    - Decode BGR
    - Grayscale
    - Resize (max 1200px height)
    - Adaptive Threshold
    - Denoise
    - BGR (3 channels)
    ↓
PaddleOCR.ocr()
    ↓
חילוץ טקסט מתוצאות
    ↓
שמירה ל-debug_ocr/xxx.txt
    ↓
טקסט סופי → OpenAI
```

**קבצים עיקריים:**
- `app/services/ocr_local.py` - OCR מקומי עם PaddleOCR
- `app/services/image_preprocess.py` - עיבוד מקדים לתמונות
- `app/services/openai_client.py` - שליחה ל-OpenAI (Vision/Text)

---

### (2) הגדרות מנוע OCR

**מנוע:** PaddleOCR PP-OCRv4

```python
PaddleOCR(
    lang="en",              # שפה: אנגלית
    use_angle_cls=True,     # זיהוי זווית אוטומטי
    ocr_version="PP-OCRv4" # גרסה מתקדמת
)
```

---

### (3) ניתוח תמונה OLD_TOWN_WHITE_COFFEE

**הערה:** הקובץ 320.jpg לא נמצא. עבור תמונות דומות:

**המלצות:**
- ✅ הגדל רזולוציה ל-1500-2000px (במקום 1200px)
- ✅ השתמש ב-`adaptive_mean` threshold (block size 15, C=5)
- ✅ הפעל sharpening (`use_sharpen=True`)
- ✅ נסה rotation testing (`try_rotations=True`)
- ✅ הקטן denoising (h=15 במקום 30)

---

### (4) לוגים מפורטים ✅

**הוספו ל-`extract_ocr_text_from_image_bytes()`:**
- ✅ הדפסת 20 השורות הראשונות
- ✅ אורך טקסט כולל
- ✅ שמירה ל-`debug_ocr/ocr_XXXX.txt`

**דוגמת לוג:**
```
[OCR] Extracted 45 lines, total text length: 1234 characters
[OCR] First 20 lines after OCR:
[OCR]   Line 1: OLD TOWN WHITE COFFEE
[OCR]   Line 2: ...
[OCR] Saved OCR text to debug file: debug_ocr/ocr_a1b2c3d4.txt
```

---

### (5) סקריפט השוואה ✅

**קובץ:** `app/services/compare_vision_ocr.py`

**שימוש:**
```bash
python -m app.services.compare_vision_ocr path/to/image.jpg
```

**מה הוא עושה:**
- מריץ `parse_receipt_with_vision()` ו-`parse_receipt_with_text()` על אותה תמונה
- משווה:
  - מספר תווים ב-OCR
  - מספר פריטים בכל מסלול
  - שמירת תוצאות ל-`debug_comparison/comparison_XXX.json`

---

### (6) פורמט תמונה ל-OCR

**נוכחי:**
- תמונה מועברת כ-**BGR (3 ערוצים)** ל-PaddleOCR
- אבל עוברת: Grayscale → Threshold (binary) → Denoise → BGR

**בעיה:**
- המרה מ-binary חזרה ל-BGR לא מוסיפה מידע
- PaddleOCR יכול לעבוד טוב יותר עם grayscale/RGB אמיתי

**שיפור שהוספנו:**
- אפשרות לנסות `adaptive_mean` threshold (טוב יותר לטקסט דק)
- אפשרות להעביר grayscale ישירות (אם PaddleOCR תומך)

---

### (7) שיפורים מהירים ✅

**כל השיפורים מיושמים בקוד:**

1. **Rotation Testing** ✅
   ```python
   extract_ocr_text_with_rotations(image_bytes, rotations=[0, 90, 270])
   ```

2. **Sharpening** ✅
   ```python
   apply_sharpen_filter(img)  # Unsharp mask
   ```

3. **Multiple Threshold Methods** ✅
   - `adaptive` - המקורי
   - `adaptive_mean` - משופר לטקסט דק
   - `otsu` - לתמונות אחידות

4. **Improved Denoising** ✅
   - h=15 במקום 30 (פחות אגרסיבי)

**שימוש:**
```python
text = extract_ocr_text_from_image_bytes(
    image_bytes,
    try_rotations=True,           # נסה רוטציות
    use_sharpen=True,             # הפעל חדות
    threshold_method="adaptive_mean"  # threshold משופר
)
```

---

## קבצים שנוצרו/עודכנו

1. ✅ `app/services/ocr_local.py` - עודכן עם לוגים ושיפורים
2. ✅ `app/services/compare_vision_ocr.py` - סקריפט השוואה חדש
3. ✅ `OCR_ANALYSIS.md` - ניתוח מפורט (אנגלית)
4. ✅ `OCR_SUMMARY_HE.md` - סיכום בעברית (קובץ זה)

---

## המלצות נוספות

1. **לבדוק את 320.jpg** - אם יש את הקובץ, להריץ עליו את השיפורים
2. **להשוות תוצאות** - להשתמש ב-`compare_vision_ocr.py` על כמה תמונות
3. **לכוונן פרמטרים** - לפי תוצאות, לכוונן threshold/denoising
4. **לשקול מודל אחר** - אם PP-OCRv4 לא מספיק, לנסות PP-OCRv3 או Tesseract

---

## דוגמת שימוש

```python
from app.services.ocr_local import extract_ocr_text_from_image_bytes

# קריאה עם כל השיפורים
with open("receipt.jpg", "rb") as f:
    image_bytes = f.read()

text = extract_ocr_text_from_image_bytes(
    image_bytes,
    try_rotations=True,
    use_sharpen=True,
    threshold_method="adaptive_mean"
)

print(f"Extracted {len(text)} characters")
```


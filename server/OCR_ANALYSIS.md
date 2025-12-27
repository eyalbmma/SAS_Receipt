# ניתוח OCR - Receipt Parser Engine

## (1) סיכום פונקציות OCR מקומי

### זרימת העבודה המלאה:

**תמונה מקורית → Preprocessing → OCR → טקסט סופי → OpenAI**

#### שלב 1: Preprocessing ב-`image_preprocess.py`
הפונקציה `preprocess_image()` מבצעת:
- **המרה ל-grayscale** (`convert("L")`)
- **Auto-crop** - הסרת שוליים ריקים/בהירים
- **Resize** - שמירה על יחס גובה-רוחב, מקסימום רוחב 1024px
- **Contrast enhancement** - הגדלת קונטרסט ב-20% (`enhancer.enhance(1.2)`)
- **Denoise** - סינון Median (גודל 3)
- **שמירה ל-JPEG** - איכות 75, עם hash SHA256
- **שמירת debug image** - `debug_images/processed_XXXX.jpg`

#### שלב 2: OCR Preprocessing ב-`ocr_local.py`
הפונקציה `preprocess_image_bytes()` מבצעת:
- **Decode bytes** - המרה ל-OpenCV (BGR)
- **המרה ל-grayscale** (`cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)`)
- **Resize** - אם גובה > 1200px, הקטנה תוך שמירה על יחס
- **Adaptive Threshold** - `ADAPTIVE_THRESH_GAUSSIAN_C`, block size 11, C=2
- **Denoising** - `fastNlMeansDenoising` עם h=30
- **המרה חזרה ל-BGR** (3 ערוצים) - PaddleOCR מצפה לתמונה צבעונית

#### שלב 3: OCR Extraction ב-`extract_ocr_text_from_image_bytes()`
- **קריאה למנוע PaddleOCR** עם התמונה המעובדת
- **חילוץ טקסט** מתוצאות OCR (תמיכה ב-2 פורמטים של API)
- **החזרת טקסט** - שורות מחוברות עם `\n`

#### שלב 4: שליחה ל-OpenAI
- **Vision Path**: `parse_receipt_with_vision()` - שולח תמונה ישירות
- **OCR Path**: `parse_receipt_with_text()` - שולח טקסט מ-OCR

---

## (2) הגדרות מנוע OCR

### מנוע: **PaddleOCR**

**קונפיגורציה מלאה:**
```python
ocr_engine = PaddleOCR(
    lang="en",                    # שפה: אנגלית
    use_angle_cls=True,           # שימוש ב-angle classification (זיהוי זווית)
    ocr_version="PP-OCRv4"       # גרסת OCR: PP-OCRv4 (הגרסה המתקדמת ביותר)
)
```

**פרמטרים נוספים (defaults):**
- `det_model_dir`: None (משתמש במודל default)
- `rec_model_dir`: None (משתמש במודל default)
- `cls_model_dir`: None (משתמש במודל default)
- `use_gpu`: False (CPU mode)
- `enable_mkldnn`: True (אופטימיזציה Intel)
- `cpu_threads`: 10

**הערות:**
- `use_angle_cls=True` - מנוע מזהה ומתקן זווית אוטומטית
- `PP-OCRv4` - הגרסה החדשה ביותר עם דיוק משופר

---

## (3) ניתוח תמונה OLD_TOWN_WHITE_COFFEE (320.jpg)

**הערה:** הקובץ 320.jpg לא נמצא בתיקייה. אם הוא קיים במקום אחר, יש לציין את הנתיב.

**עבור תמונות דומות (קבלות עם טקסט דק ומטושטש):**

### המלצות ספציפיות ל-preprocessing:

1. **הגדלת רזולוציה** - כן, מומלץ:
   - במקום resize ל-1024px, לשמור על רזולוציה גבוהה יותר (1500-2000px)
   - טקסט דק דורש יותר פיקסלים לזיהוי מדויק

2. **שינוי Threshold** - כן, מומלץ:
   - במקום `ADAPTIVE_THRESH_GAUSSIAN_C` עם block size 11, לנסות:
     - `ADAPTIVE_THRESH_MEAN_C` עם block size גדול יותר (15-21)
     - או `OTSU` threshold אם התמונה אחידה
   - C parameter: במקום 2, לנסות 5-10

3. **הורדת רעש/רקע** - כן, מומלץ:
   - `fastNlMeansDenoising` עם h=30 יכול להיות אגרסיבי מדי
   - לנסות h=10-15
   - או להשתמש ב-`bilateralFilter` במקום

4. **שיפורים נוספים:**
   - **Contrast enhancement** - להגדיל מ-1.2 ל-1.5-2.0
   - **Sharpening** - להוסיף unsharp mask לפני OCR
   - **Gamma correction** - לשפר בהירות

---

## (4) לוגים מפורטים ב-extract_ocr_text_from_image_bytes

(ראה קוד מעודכן למטה)

---

## (5) סקריפט השוואה Vision vs OCR

(ראה קוד למטה)

---

## (6) פורמט תמונה ל-OCR

**נוכחי:**
- התמונה מועברת כ-**BGR (3 ערוצים)** ל-PaddleOCR
- אבל לפני זה היא עוברת:
  1. Grayscale conversion
  2. Adaptive threshold (binary)
  3. Denoising
  4. **המרה חזרה ל-BGR** (שורה 80 ב-ocr_local.py)

**בעיה:**
- PaddleOCR יכול לעבוד טוב יותר עם תמונות grayscale או RGB אמיתי
- המרה מ-binary חזרה ל-BGR לא מוסיפה מידע

**המלצה:**
- לנסות להעביר תמונה grayscale ישירות (אם PaddleOCR תומך)
- או לשמור RGB/grayscale לפני threshold ולנסות גם את זה
- לבדוק אם adaptive threshold באמת עוזר או מזיק

---

## (7) שיפורים מהירים ל-OCR - מיושם!

### שיפורים שהוספו לקוד:

1. **Rotation testing** ✅
   - פונקציה חדשה: `extract_ocr_text_with_rotations()`
   - מנסה 0°, 90°, 270° אוטומטית
   - בוחרת את התוצאה עם הכי הרבה שורות

2. **Sharpening** ✅
   - פונקציה חדשה: `apply_sharpen_filter()`
   - משתמש ב-unsharp mask
   - ניתן להפעיל עם `use_sharpen=True`

3. **Multiple threshold methods** ✅
   - `adaptive` - המקורי (Gaussian)
   - `adaptive_mean` - טוב יותר לטקסט דק (block size 15, C=5)
   - `otsu` - טוב לתמונות עם היסטוגרמה דו-מודאלית

4. **Improved denoising** ✅
   - הורדת h מ-30 ל-15 (פחות אגרסיבי)
   - שומר על פרטים עדינים יותר

### שימוש:

```python
# שימוש בסיסי עם שיפורים
text = extract_ocr_text_from_image_bytes(
    image_bytes,
    try_rotations=True,      # נסה רוטציות
    use_sharpen=True,        # הפעל חדות
    threshold_method="adaptive_mean"  # שיטת threshold משופרת
)
```

### המלצות ספציפיות ל-OLD_TOWN_WHITE_COFFEE:

1. **הפעל rotation testing** - `try_rotations=True`
2. **הפעל sharpening** - `use_sharpen=True`
3. **השתמש ב-adaptive_mean** - `threshold_method="adaptive_mean"`
4. **שקול להגדיל target_height** - מ-1200 ל-1500-2000px עבור טקסט דק


"""
Production-grade image preprocessing for OCR accuracy using OpenCV.
Optimized for receipt parsing with OpenAI Vision API.
"""
import cv2
import logging
import numpy as np

logger = logging.getLogger(__name__)

MAX_WIDTH = 1600         # כדי לתת יותר פיקסלים לטקסט
UPSCALE_FACTOR = 2       # אפשר להשאיר כמו שהוא
JPEG_QUALITY = 90        # פחות דחיסה → פחות ארטיפקטים סביב ספרות

# Below this contrast, we consider the image "too faded" for reliable OCR
# Typical values: very faded receipts < 10, normal receipts > 18-25
MIN_CONTRAST_FOR_VISION = 15.0  # Reject very faded receipts like 232.jpg while allowing normal receipts


def _load_image_from_bytes(image_bytes: bytes) -> np.ndarray:
    np_arr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
    return img


def _resize_for_vision(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]

    # upscale small images (helps with tiny digits like 3.00 or 2/7)
    if w < 600:
        img = cv2.resize(
            img,
            (w * UPSCALE_FACTOR, h * UPSCALE_FACTOR),
            interpolation=cv2.INTER_CUBIC
        )
        h, w = img.shape[:2]

    # downscale very large images (speed + OpenAI token optimization)
    if w > MAX_WIDTH:
        scale = MAX_WIDTH / w
        img = cv2.resize(
            img,
            (int(w * scale), int(h * scale)),
            interpolation=cv2.INTER_AREA
        )

    return img


def auto_crop_receipt(img: np.ndarray, padding: int = 20) -> np.ndarray:
    """
    Automatically crop the receipt area to remove large white margins.
    Works on the BGR image. If no meaningful contour is found, returns
    the original image unchanged.
    
    Avoids over-aggressive horizontal cropping that might cut off prices/totals
    on the right side of receipts.
    """
    if img is None:
        return img

    # Keep original dimensions before any cropping
    orig_height, orig_width = img.shape[:2]

    # Work on grayscale for contour detection
    if len(img.shape) == 3:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    else:
        gray = img

    # Invert + Otsu to detect dark text on bright background
    try:
        _, thresh = cv2.threshold(
            gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
        )
    except cv2.error:
        # Fallback: if threshold fails for any reason, return original
        return img

    contours, _ = cv2.findContours(
        thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    if not contours:
        return img

    # Take the largest contour (assume it's the receipt body)
    largest = max(contours, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(largest)

    # Apply padding but keep inside image boundaries
    height, width = gray.shape[:2]
    x1 = max(x - padding, 0)
    y1 = max(y - padding, 0)
    x2 = min(x + w + padding, width)
    y2 = min(y + h + padding, height)

    # Basic sanity check: if crop is too small, keep original
    if (x2 - x1) < width * 0.3 or (y2 - y1) < height * 0.3:
        return img

    # Calculate width ratio to avoid over-aggressive horizontal cropping
    bbox_width = x2 - x1
    width_ratio = bbox_width / float(orig_width)
    
    # If we are cutting off more than 20% of the width,
    # avoid horizontal cropping and only crop vertically.
    SAFE_WIDTH_RATIO = 0.80  # Keep at least 80% of original width
    
    if width_ratio >= SAFE_WIDTH_RATIO:
        # Safe: crop normally using full bbox
        return img[y1:y2, x1:x2]
    else:
        # Dangerous: keep full width, only crop top/bottom
        # (use bbox's Y but preserve X = [0, orig_width])
        logger.warning(
            "[Preprocess] Horizontal crop too aggressive (width_ratio=%.2f), "
            "keeping full width for this image.",
            width_ratio,
        )
        safe_top = max(y1, 0)
        safe_bottom = min(y2, orig_height)
        return img[safe_top:safe_bottom, 0:orig_width]


def measure_image_contrast(image_bytes: bytes) -> float:
    """
    Measure image contrast from raw bytes.
    Returns the standard deviation of pixel intensities in grayscale.
    Higher = more contrast.
    
    Args:
        image_bytes: Raw image bytes (any format)
        
    Returns:
        Contrast value as float (0.0 if image cannot be loaded)
    """
    img = _load_image_from_bytes(image_bytes)
    if img is None:
        return 0.0
    
    # Convert to grayscale
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    
    # Compute contrast as standard deviation of pixel intensities
    return float(np.std(gray.astype("float32")))


def preprocess_image_for_vision(image_bytes: bytes) -> bytes:
    """
    Production-grade preprocessing optimized for OCR accuracy + performance:

    Steps:
      1. decode → OpenCV array
      2. resize (limit max width + optional upscale)
      3. auto-crop to remove large white margins
      4. JPEG encode (quality=90, color image)
    All operations are done in memory (RAM).
    No disk writes are allowed.
    
    Note: Contrast check is performed in openai_client.py before calling this function.
    """
    img = _load_image_from_bytes(image_bytes)
    if img is None:
        return image_bytes

    # 1) resize
    img = _resize_for_vision(img)

    # 2) auto-crop receipt area
    img = auto_crop_receipt(img)

    # 3) encode as JPEG (color image, no CLAHE/threshold/sharpen)
    encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY]
    ok, buf = cv2.imencode(".jpg", img, encode_params)
    if not ok:
        return image_bytes

    return buf.tobytes()

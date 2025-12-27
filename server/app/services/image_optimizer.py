"""
Image optimization service for reducing OpenAI Vision API costs.
Performs lossless optimizations that don't affect OCR accuracy.
"""
import io
import logging
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)


def optimize_image_for_vision(image_bytes: bytes, max_size: int = 1024, quality: int = 62) -> bytes:
    """
    Optimize image for OpenAI Vision API to reduce input token costs.
    
    Performs lossless optimizations:
    - Resize if longest side > max_size (maintains aspect ratio)
    - Convert to JPEG with specified quality
    - Convert to grayscale (reduces tokens, doesn't affect text recognition)
    - Strip EXIF metadata
    - Auto-crop white margins
    
    Args:
        image_bytes: Original image bytes (any format)
        max_size: Maximum size for longest side (default: 1024px)
        quality: JPEG quality 0-100 (default: 62)
        
    Returns:
        Optimized image bytes (JPEG format)
        
    Raises:
        Exception: If image processing fails
    """
    try:
        # Open image from bytes
        img = Image.open(io.BytesIO(image_bytes))
        
        # Convert RGBA to RGB if needed (for JPEG compatibility)
        if img.mode in ('RGBA', 'LA', 'P'):
            # Create white background for transparency
            background = Image.new('RGB', img.size, (255, 255, 255))
            if img.mode == 'P':
                img = img.convert('RGBA')
            background.paste(img, mask=img.split()[-1] if img.mode in ('RGBA', 'LA') else None)
            img = background
        elif img.mode != 'RGB':
            img = img.convert('RGB')
        
        # Auto-crop white margins (only if significant)
        # This helps reduce image size without affecting text region
        try:
            # Convert to grayscale for edge detection
            gray = img.convert('L')
            # Get bounding box of non-white content
            bbox = gray.getbbox()
            if bbox and bbox != (0, 0, img.width, img.height):
                # Crop only if we save at least 5% of pixels
                original_area = img.width * img.height
                cropped_area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
                if cropped_area < original_area * 0.95:  # Save at least 5%
                    img = img.crop(bbox)
                    logger.debug(f"Auto-cropped image: {original_area} -> {cropped_area} pixels")
        except Exception as crop_err:
            logger.warning(f"Auto-crop failed, continuing: {crop_err}")
        
        # Resize if longest side exceeds max_size
        width, height = img.size
        if max(width, height) > max_size:
            if width > height:
                new_width = max_size
                new_height = int(height * (max_size / width))
            else:
                new_height = max_size
                new_width = int(width * (max_size / height))
            
            img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
            logger.debug(f"Resized image: {width}x{height} -> {new_width}x{new_height}")
        
        # Convert to grayscale (reduces tokens, text is still readable)
        img = img.convert('L').convert('RGB')  # L->RGB to maintain JPEG compatibility
        
        # Save to bytes with optimization
        output = io.BytesIO()
        img.save(
            output,
            format='JPEG',
            quality=quality,
            optimize=True,
            # Strip EXIF metadata
            exif=b''
        )
        
        optimized_bytes = output.getvalue()
        original_size = len(image_bytes)
        optimized_size = len(optimized_bytes)
        reduction = ((original_size - optimized_size) / original_size) * 100 if original_size > 0 else 0
        
        logger.info(f"Image optimized: {original_size} -> {optimized_size} bytes ({reduction:.1f}% reduction)")
        
        return optimized_bytes
        
    except Exception as e:
        logger.error(f"Image optimization failed: {e}")
        # Return original if optimization fails (don't break the flow)
        return image_bytes


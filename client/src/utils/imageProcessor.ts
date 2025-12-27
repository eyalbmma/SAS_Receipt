/**
 * Client-side image processing utilities
 * - Resize to max 1000px longest side (minimum 800-1000px to preserve quality)
 * - Convert to JPEG with high quality (0.8) to preserve small digits and decimal dots
 * - Strip EXIF metadata (non-destructive)
 * 
 * Note: No grayscale conversion or other preprocessing - server handles all preprocessing
 */

const MAX_DIMENSION = 1000; // Minimum 800-1000px to preserve text quality
const JPEG_QUALITY = 0.8; // High quality to preserve small digits and decimal dots

export interface ProcessedImage {
  file: File;
  originalSize: number;
  processedSize: number;
  hash: string;
}

/**
 * Check if file type is supported
 */
export function isSupportedImageType(file: File): boolean {
  const supportedTypes = ['image/jpeg', 'image/jpg', 'image/png', 'image/webp'];
  const fileType = file.type.toLowerCase();
  return supportedTypes.includes(fileType);
}

/**
 * Compute SHA256 hash of file content
 */
export async function computeFileHash(file: File): Promise<string> {
  const arrayBuffer = await file.arrayBuffer();
  const hashBuffer = await crypto.subtle.digest('SHA-256', arrayBuffer);
  const hashArray = Array.from(new Uint8Array(hashBuffer));
  return hashArray.map(b => b.toString(16).padStart(2, '0')).join('');
}

/**
 * Load image from File to Image element
 */
function loadImage(file: File): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = URL.createObjectURL(file);
  });
}

/**
 * Resize image maintaining aspect ratio
 * Longest side will be max MAX_DIMENSION pixels (minimum 800-1000px)
 * Only resize if image is larger than MAX_DIMENSION to preserve quality
 */
function calculateDimensions(
  width: number,
  height: number
): { width: number; height: number } {
  const longestSide = Math.max(width, height);
  
  // Don't resize if already at or below MAX_DIMENSION (preserves quality)
  if (longestSide <= MAX_DIMENSION) {
    return { width, height };
  }
  
  // Only resize if larger than MAX_DIMENSION
  const ratio = MAX_DIMENSION / longestSide;
  return {
    width: Math.round(width * ratio),
    height: Math.round(height * ratio),
  };
}

/**
 * Process image: resize (if needed), convert to JPEG with high quality, strip EXIF
 * No grayscale conversion or other preprocessing - server handles all preprocessing
 */
export async function processImage(file: File): Promise<ProcessedImage> {
  // Validate file type
  if (!isSupportedImageType(file)) {
    throw new Error(`Unsupported file type: ${file.type}. Supported: JPG, PNG, WEBP`);
  }

  // Load image
  const img = await loadImage(file);
  
  // Calculate new dimensions
  const { width, height } = calculateDimensions(img.width, img.height);
  
  // Create canvas
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  
  if (!ctx) {
    throw new Error('Failed to get canvas context');
  }
  
  // Draw image to canvas (this strips EXIF automatically)
  // No grayscale conversion - server handles all preprocessing
  ctx.drawImage(img, 0, 0, width, height);
  
  // Convert to JPEG blob with high quality (0.8) to preserve small digits and decimal dots
  // Canvas automatically strips EXIF metadata (non-destructive)
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          reject(new Error('Failed to convert image to blob'));
          return;
        }
        
        // Create new File with .jpg extension
        const originalName = file.name;
        const nameWithoutExt = originalName.replace(/\.[^/.]+$/, '');
        const processedFile = new File(
          [blob],
          `${nameWithoutExt}.jpg`,
          { type: 'image/jpeg' }
        );
        
        // Compute hash of processed file
        computeFileHash(processedFile)
          .then((hash) => {
            resolve({
              file: processedFile,
              originalSize: file.size,
              processedSize: processedFile.size,
              hash,
            });
          })
          .catch(reject);
        
        // Clean up object URL
        URL.revokeObjectURL(img.src);
      },
      'image/jpeg',
      JPEG_QUALITY
    );
  });
}

/**
 * Process multiple images
 */
export async function processImages(
  files: File[]
): Promise<ProcessedImage[]> {
  const results = await Promise.all(
    files.map((file) => processImage(file))
  );
  return results;
}


/**
 * Duplicate detection using SHA256 hashes stored in localStorage
 */

const STORAGE_KEY = 'receipt_file_hashes';

interface StoredHash {
  hash: string;
  filename: string;
  uploadedAt: string;
}

/**
 * Get all stored hashes from localStorage
 */
function getStoredHashes(): StoredHash[] {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (!stored) return [];
    return JSON.parse(stored) as StoredHash[];
  } catch {
    return [];
  }
}

/**
 * Save hash to localStorage
 */
function saveHash(hash: string, filename: string): void {
  try {
    const hashes = getStoredHashes();
    // Check if hash already exists
    if (!hashes.some((h) => h.hash === hash)) {
      hashes.push({
        hash,
        filename,
        uploadedAt: new Date().toISOString(),
      });
      localStorage.setItem(STORAGE_KEY, JSON.stringify(hashes));
    }
  } catch (error) {
    console.warn('Failed to save hash to localStorage:', error);
  }
}

/**
 * Check if file hash already exists (duplicate)
 */
export function isDuplicate(hash: string): boolean {
  const hashes = getStoredHashes();
  return hashes.some((h) => h.hash === hash);
}

/**
 * Mark file as processed (save hash)
 */
export function markAsProcessed(hash: string, filename: string): void {
  saveHash(hash, filename);
}

/**
 * Get duplicate info if exists
 */
export function getDuplicateInfo(hash: string): StoredHash | null {
  const hashes = getStoredHashes();
  return hashes.find((h) => h.hash === hash) || null;
}

/**
 * Clear all stored hashes (for testing/debugging)
 */
export function clearStoredHashes(): void {
  localStorage.removeItem(STORAGE_KEY);
}


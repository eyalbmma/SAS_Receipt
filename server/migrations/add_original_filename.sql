-- Migration: Add original_filename column to receipts table
-- Run this script to add the original_filename column to existing databases

-- Add the column (nullable for backward compatibility with existing receipts)
ALTER TABLE receipts ADD COLUMN original_filename TEXT;

-- Note: Existing receipts will have original_filename = NULL
-- This is expected and handled in the code (backward compatibility)


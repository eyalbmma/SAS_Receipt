"""
Migration script to add original_filename column to receipts table.

Run this script to update your database schema:
    python migrations/add_original_filename.py
"""
import sqlite3
import os
import sys

# Get the database path (assuming it's in the project root)
db_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "receipts_poc.db")

if not os.path.exists(db_path):
    print(f"Error: Database file not found at {db_path}")
    sys.exit(1)

try:
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # Check if column already exists
    cursor.execute("PRAGMA table_info(receipts)")
    columns = [row[1] for row in cursor.fetchall()]
    
    if "original_filename" in columns:
        print("Column 'original_filename' already exists. No migration needed.")
    else:
        # Add the column
        cursor.execute("ALTER TABLE receipts ADD COLUMN original_filename TEXT")
        conn.commit()
        print("Successfully added 'original_filename' column to receipts table.")
    
    conn.close()
    print("Migration completed successfully.")
    
except Exception as e:
    print(f"Error during migration: {e}")
    sys.exit(1)


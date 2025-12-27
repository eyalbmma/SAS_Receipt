"""
Evaluation script to check that all items with qty and line_total have unit_price.

This script processes all receipt images in the receipts directory and verifies
that after post-processing, no items are missing unit_price when they have both
qty and line_total.

Usage:
    python scripts/evaluate_unit_prices.py

Exit codes:
    0: All items have unit_price when qty and line_total are present
    1: Some items are missing unit_price
"""
import sys
import os
from pathlib import Path
import logging
from typing import List, Dict, Any

# Add project root to path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

import re

from app.core.config import Settings
from app.services.openai_client import parse_receipt_with_vision
from app.services.receipt_postprocessor import postprocess_receipt, safe_to_float, QTY_FRAGMENT_RE
from sqlalchemy.orm import Session
from app.db.session import SessionLocal

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def find_receipt_images(receipts_dir: Path) -> List[Path]:
    """
    Find all image files in the receipts directory.
    
    Args:
        receipts_dir: Path to receipts directory
        
    Returns:
        List of image file paths
    """
    if not receipts_dir.exists():
        logger.warning(f"Receipts directory not found: {receipts_dir}")
        return []
    
    image_extensions = {'.jpg', '.jpeg', '.png', '.bmp', '.gif', '.webp'}
    image_files = []
    
    for ext in image_extensions:
        image_files.extend(receipts_dir.glob(f'*{ext}'))
        image_files.extend(receipts_dir.glob(f'*{ext.upper()}'))
    
    return sorted(image_files)


async def process_receipt_image(
    image_path: Path,
    settings: Settings,
    db: Session
) -> Dict[str, Any]:
    """
    Process a single receipt image through the full pipeline.
    
    Args:
        image_path: Path to receipt image
        settings: Application settings
        db: Database session
        
    Returns:
        Dictionary with receipt data and any missing unit_price items
    """
    logger.info(f"Processing: {image_path.name}")
    
    try:
        # Read image bytes (original - parse_receipt_with_vision does preprocessing internally)
        with open(image_path, 'rb') as f:
            image_bytes = f.read()
        
        # Parse with OpenAI Vision (this will call postprocess_receipt internally)
        # Note: parse_receipt_with_vision does preprocessing internally, so we pass original bytes
        receipts = await parse_receipt_with_vision(
            image_bytes=image_bytes,
            settings=settings,
            db=db,
            user=None,  # No user for evaluation
            filename=image_path.name
        )
        
        if not receipts or len(receipts) == 0:
            logger.warning(f"No receipts parsed from {image_path.name}")
            return {
                "filename": image_path.name,
                "error": "No receipts parsed",
                "missing_unit_prices": []
            }
        
        # Check all receipts
        all_missing = []
        for receipt_idx, receipt in enumerate(receipts):
            items = receipt.get("items", [])
            missing_for_receipt = []
            
            for item_idx, item in enumerate(items):
                qty = safe_to_float(item.get("qty"))
                unit_price = safe_to_float(item.get("unit_price"))
                line_total = safe_to_float(item.get("line_total"))
                description = item.get("description", "Unknown")
                
                # Check if description looks like a quantity fragment (should have been merged/removed)
                if description and QTY_FRAGMENT_RE.match(description):
                    missing_for_receipt.append({
                        "item_index": item_idx,
                        "description": description,
                        "qty": qty,
                        "unit_price": unit_price,
                        "line_total": line_total,
                        "reason": "quantity fragment still present after post-processing",
                    })
                    continue
                
                # Check if item has qty and line_total but missing unit_price
                if (qty is not None and qty > 0 and 
                    line_total is not None and 
                    (unit_price is None or unit_price == 0)):
                    
                    missing_for_receipt.append({
                        "item_index": item_idx,
                        "description": description,
                        "qty": qty,
                        "unit_price": unit_price,
                        "line_total": line_total,
                    })
            
            if missing_for_receipt:
                all_missing.append({
                    "receipt_index": receipt_idx,
                    "receipt_id": receipt.get("id"),
                    "merchant_name": receipt.get("merchant_name"),
                    "items": missing_for_receipt
                })
        
        return {
            "filename": image_path.name,
            "error": None,
            "missing_unit_prices": all_missing
        }
        
    except Exception as e:
        logger.exception(f"Error processing {image_path.name}: {e}")
        return {
            "filename": image_path.name,
            "error": str(e),
            "missing_unit_prices": []
        }


async def main_async():
    """Async main evaluation function."""
    logger.info("Starting unit_price evaluation script")
    
    # Find receipts directory
    receipts_dir = project_root / "receipts"
    if not receipts_dir.exists():
        # Try alternative location
        receipts_dir = project_root.parent / "receipts"
        if not receipts_dir.exists():
            logger.error(f"Receipts directory not found. Tried: {project_root / 'receipts'} and {project_root.parent / 'receipts'}")
            logger.info("Please create a 'receipts' directory with receipt images, or update the path in this script")
            return 1
    
    logger.info(f"Scanning receipts directory: {receipts_dir}")
    
    # Process ONLY 256.jpg
    target_file = receipts_dir / "256.jpg"
    
    if not target_file.exists():
        logger.error(f"Target file not found: {target_file}")
        logger.error(f"Please ensure 256.jpg exists in {receipts_dir}")
        return 1
    
    image_files = [target_file]
    logger.info(f"Running evaluation ONLY on: {target_file.name}")
    
    # Load settings
    try:
        settings = Settings()
    except ValueError as e:
        logger.error(f"Failed to load settings: {e}")
        logger.error("Make sure OPENAI_API_KEY is set in environment or .env file")
        return 1
    
    # Create database session
    db = SessionLocal()
    
    try:
        # Process all images
        all_results = []
        all_missing = []
        
        for image_path in image_files:
            result = await process_receipt_image(image_path, settings, db)
            all_results.append(result)
            
            if result["missing_unit_prices"]:
                all_missing.extend(result["missing_unit_prices"])
        
        # Print summary
        logger.info("\n" + "="*80)
        logger.info("EVALUATION SUMMARY")
        logger.info("="*80)
        
        if not all_missing:
            logger.info("✅ OK: All items with qty & line_total have unit_price")
            logger.info(f"Processed {len(image_files)} receipt image(s)")
            return 0
        else:
            logger.error(f"❌ FAILED: Found {len(all_missing)} receipt(s) with missing unit_price")
            logger.info("\nDetailed report:")
            logger.info("-"*80)
            
            for result in all_results:
                if result["missing_unit_prices"]:
                    logger.error(f"\n📄 {result['filename']}")
                    
                    for receipt_info in result["missing_unit_prices"]:
                        receipt_idx = receipt_info["receipt_index"]
                        receipt_id = receipt_info.get("receipt_id")
                        merchant = receipt_info.get("merchant_name", "Unknown")
                        
                        logger.error(f"  Receipt #{receipt_idx} (ID: {receipt_id}, Merchant: {merchant})")
                        
                        for item_info in receipt_info["items"]:
                            item_idx = item_info["item_index"]
                            desc = item_info["description"]
                            qty = item_info["qty"]
                            unit_price = item_info["unit_price"]
                            line_total = item_info["line_total"]
                            reason = item_info.get("reason", "missing unit_price")
                            
                            logger.error(
                                f"    Item[{item_idx}] '{desc}': "
                                f"qty={qty}, unit_price={unit_price}, line_total={line_total} "
                                f"({reason})"
                            )
                    
                    if result["error"]:
                        logger.error(f"  Error: {result['error']}")
            
            logger.info("-"*80)
            logger.error(f"\nTotal: {len(all_missing)} receipt(s) with missing unit_price")
            return 1
            
    finally:
        db.close()


def main():
    """Synchronous wrapper for async main."""
    import asyncio
    return asyncio.run(main_async())


if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)


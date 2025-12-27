"""
Evaluation script for OCR accuracy on receipt samples.
Computes CER/WER and field accuracy (merchant, date, total_amount).

Usage:
    python -m scripts.eval_ocr_on_samples
"""
import json
import logging
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from datetime import datetime

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services.ocr_local import extract_enhanced_ocr

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def levenshtein_distance(s1: str, s2: str) -> int:
    """Calculate Levenshtein distance between two strings."""
    if len(s1) < len(s2):
        return levenshtein_distance(s2, s1)
    
    if len(s2) == 0:
        return len(s1)
    
    previous_row = range(len(s2) + 1)
    for i, c1 in enumerate(s1):
        current_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = previous_row[j + 1] + 1
            deletions = current_row[j] + 1
            substitutions = previous_row[j] + (c1 != c2)
            current_row.append(min(insertions, deletions, substitutions))
        previous_row = current_row
    
    return previous_row[-1]


def compute_cer(predicted: str, ground_truth: str) -> float:
    """
    Compute Character Error Rate (CER).
    
    Args:
        predicted: Predicted text
        ground_truth: Ground truth text
        
    Returns:
        CER as a float (0.0 = perfect, higher = worse)
    """
    if not ground_truth:
        return 1.0 if predicted else 0.0
    
    distance = levenshtein_distance(predicted, ground_truth)
    return distance / len(ground_truth)


def compute_wer(predicted: str, ground_truth: str) -> float:
    """
    Compute Word Error Rate (WER).
    
    Args:
        predicted: Predicted text
        ground_truth: Ground truth text
        
    Returns:
        WER as a float (0.0 = perfect, higher = worse)
    """
    pred_words = predicted.split()
    gt_words = ground_truth.split()
    
    if not gt_words:
        return 1.0 if pred_words else 0.0
    
    distance = levenshtein_distance(" ".join(pred_words), " ".join(gt_words))
    return distance / len(gt_words)


def normalize_date_for_comparison(date_str: Optional[str]) -> Optional[Tuple[int, int, int]]:
    """
    Normalize date string to (year, month, day) tuple for comparison.
    
    Args:
        date_str: ISO format date string or None
        
    Returns:
        Tuple of (year, month, day) or None
    """
    if not date_str:
        return None
    
    try:
        dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
        return (dt.year, dt.month, dt.day)
    except (ValueError, AttributeError):
        return None


def normalize_amount_for_comparison(amount_str: Optional[str]) -> Optional[float]:
    """
    Normalize amount string to float for comparison.
    
    Args:
        amount_str: Amount string (e.g., "16.51") or None
        
    Returns:
        Float value or None
    """
    if not amount_str:
        return None
    
    try:
        return float(amount_str)
    except (ValueError, TypeError):
        return None


def evaluate_sample(image_path: Path, ground_truth: Dict) -> Dict:
    """
    Evaluate OCR on a single sample.
    
    Args:
        image_path: Path to receipt image
        ground_truth: Ground truth dictionary with 'text', 'merchant', 'date', 'total'
        
    Returns:
        Dictionary with evaluation metrics
    """
    # Read image bytes
    with open(image_path, 'rb') as f:
        image_bytes = f.read()
    
    # Run enhanced OCR
    try:
        ocr_result = extract_enhanced_ocr(image_bytes, is_pdf_page=False)
    except Exception as e:
        logger.error(f"Error processing {image_path}: {e}")
        return {
            'image': str(image_path),
            'error': str(e),
            'cer': 1.0,
            'wer': 1.0,
            'merchant_correct': False,
            'date_correct': False,
            'total_correct': False
        }
    
    # Compute CER and WER on full text
    predicted_text = ocr_result.get('text', '')
    ground_truth_text = ground_truth.get('text', '')
    cer = compute_cer(predicted_text, ground_truth_text)
    wer = compute_wer(predicted_text, ground_truth_text)
    
    # Check merchant accuracy
    predicted_merchant = ocr_result.get('merchant', '')
    ground_truth_merchant = ground_truth.get('merchant', '')
    merchant_correct = (predicted_merchant and ground_truth_merchant and 
                       predicted_merchant.upper() == ground_truth_merchant.upper())
    
    # Check date accuracy (compare year, month, day)
    predicted_date = normalize_date_for_comparison(ocr_result.get('date'))
    ground_truth_date = None
    if ground_truth.get('date'):
        try:
            if isinstance(ground_truth['date'], str):
                ground_truth_date = normalize_date_for_comparison(ground_truth['date'])
            elif isinstance(ground_truth['date'], dict):
                # Format: {'year': 2024, 'month': 12, 'day': 15}
                year = ground_truth['date'].get('year')
                month = ground_truth['date'].get('month')
                day = ground_truth['date'].get('day')
                if year and month and day:
                    ground_truth_date = (year, month, day)
        except Exception as e:
            logger.warning(f"Error parsing ground truth date: {e}")
    
    date_correct = (predicted_date is not None and ground_truth_date is not None and
                   predicted_date == ground_truth_date)
    
    # Check total amount accuracy (within 0.01 tolerance)
    predicted_total = normalize_amount_for_comparison(ocr_result.get('total'))
    ground_truth_total = normalize_amount_for_comparison(ground_truth.get('total'))
    total_correct = False
    if predicted_total is not None and ground_truth_total is not None:
        total_correct = abs(predicted_total - ground_truth_total) < 0.01
    
    return {
        'image': str(image_path),
        'cer': cer,
        'wer': wer,
        'merchant_correct': merchant_correct,
        'date_correct': date_correct,
        'total_correct': total_correct,
        'predicted_merchant': predicted_merchant,
        'ground_truth_merchant': ground_truth_merchant,
        'predicted_date': ocr_result.get('date'),
        'ground_truth_date': ground_truth.get('date'),
        'predicted_total': ocr_result.get('total'),
        'ground_truth_total': ground_truth.get('total'),
        'quality_score': ocr_result.get('quality_score', 0.0)
    }


def load_ground_truth(samples_dir: Path) -> Dict[str, Dict]:
    """
    Load ground truth data from JSON files in samples directory.
    
    Expected structure:
    - samples/receipts/image1.jpg
    - samples/receipts/image1.json (ground truth)
    
    Args:
        samples_dir: Path to samples directory
        
    Returns:
        Dictionary mapping image filename to ground truth data
    """
    ground_truths = {}
    
    for json_file in samples_dir.glob("*.json"):
        image_name = json_file.stem
        image_path = samples_dir / f"{image_name}.jpg"
        
        # Also check for .png
        if not image_path.exists():
            image_path = samples_dir / f"{image_name}.png"
        
        if not image_path.exists():
            logger.warning(f"Image not found for {json_file}")
            continue
        
        try:
            with open(json_file, 'r', encoding='utf-8') as f:
                gt_data = json.load(f)
            ground_truths[image_name] = gt_data
        except Exception as e:
            logger.error(f"Error loading {json_file}: {e}")
    
    return ground_truths


def main():
    """Main evaluation function."""
    # Find samples directory
    project_root = Path(__file__).parent.parent
    samples_dir = project_root / "samples" / "receipts"
    
    if not samples_dir.exists():
        logger.warning(f"Samples directory not found: {samples_dir}")
        logger.info("Creating samples directory structure...")
        samples_dir.mkdir(parents=True, exist_ok=True)
        
        # Create example ground truth file
        example_gt = {
            "text": "Example receipt text...",
            "merchant": "AEON CO. (M) BHD",
            "date": "2024-12-15",
            "total": "123.45"
        }
        example_path = samples_dir / "example.json"
        with open(example_path, 'w', encoding='utf-8') as f:
            json.dump(example_gt, f, indent=2)
        
        logger.info(f"Created example ground truth file: {example_path}")
        logger.info("Please add receipt images and corresponding JSON files to this directory.")
        return
    
    # Load ground truth data
    ground_truths = load_ground_truth(samples_dir)
    
    if not ground_truths:
        logger.warning("No ground truth files found in samples directory")
        return
    
    logger.info(f"Found {len(ground_truths)} ground truth files")
    
    # Evaluate each sample
    results = []
    for image_name, ground_truth in ground_truths.items():
        # Try to find image file
        image_path = None
        for ext in ['.jpg', '.jpeg', '.png', '.JPG', '.JPEG', '.PNG']:
            candidate = samples_dir / f"{image_name}{ext}"
            if candidate.exists():
                image_path = candidate
                break
        
        if not image_path:
            logger.warning(f"Image not found for {image_name}")
            continue
        
        logger.info(f"Evaluating {image_path.name}...")
        result = evaluate_sample(image_path, ground_truth)
        results.append(result)
    
    if not results:
        logger.warning("No samples were evaluated")
        return
    
    # Compute aggregate metrics
    total_samples = len(results)
    avg_cer = sum(r['cer'] for r in results) / total_samples
    avg_wer = sum(r['wer'] for r in results) / total_samples
    
    merchant_correct_count = sum(1 for r in results if r.get('merchant_correct', False))
    date_correct_count = sum(1 for r in results if r.get('date_correct', False))
    total_correct_count = sum(1 for r in results if r.get('total_correct', False))
    
    merchant_accuracy = merchant_correct_count / total_samples if total_samples > 0 else 0.0
    date_accuracy = date_correct_count / total_samples if total_samples > 0 else 0.0
    total_accuracy = total_correct_count / total_samples if total_samples > 0 else 0.0
    
    avg_quality_score = sum(r.get('quality_score', 0.0) for r in results) / total_samples
    
    # Print summary
    print("\n" + "="*80)
    print("OCR EVALUATION SUMMARY")
    print("="*80)
    print(f"Total samples: {total_samples}")
    print(f"\nText Accuracy:")
    print(f"  Average CER (Character Error Rate): {avg_cer:.4f}")
    print(f"  Average WER (Word Error Rate): {avg_wer:.4f}")
    print(f"\nField Accuracy:")
    print(f"  Merchant: {merchant_correct_count}/{total_samples} ({merchant_accuracy*100:.1f}%)")
    print(f"  Date: {date_correct_count}/{total_samples} ({date_accuracy*100:.1f}%)")
    print(f"  Total Amount: {total_correct_count}/{total_samples} ({total_accuracy*100:.1f}%)")
    print(f"\nAverage Quality Score: {avg_quality_score:.2f}")
    print("\n" + "="*80)
    
    # Print detailed results
    print("\nDETAILED RESULTS:")
    print("-"*80)
    for i, result in enumerate(results, 1):
        print(f"\n{i}. {Path(result['image']).name}")
        print(f"   CER: {result['cer']:.4f}, WER: {result['wer']:.4f}")
        print(f"   Quality Score: {result.get('quality_score', 0.0):.2f}")
        print(f"   Merchant: {'✓' if result.get('merchant_correct') else '✗'} "
              f"(Predicted: {result.get('predicted_merchant')}, "
              f"GT: {result.get('ground_truth_merchant')})")
        print(f"   Date: {'✓' if result.get('date_correct') else '✗'} "
              f"(Predicted: {result.get('predicted_date')}, "
              f"GT: {result.get('ground_truth_date')})")
        print(f"   Total: {'✓' if result.get('total_correct') else '✗'} "
              f"(Predicted: {result.get('predicted_total')}, "
              f"GT: {result.get('ground_truth_total')})")
    
    # Check if accuracy targets are met
    print("\n" + "="*80)
    print("ACCURACY TARGETS:")
    print("-"*80)
    target_accuracy = 0.95
    merchant_met = merchant_accuracy >= target_accuracy
    date_met = date_accuracy >= target_accuracy
    total_met = total_accuracy >= target_accuracy
    
    print(f"Merchant accuracy >= 95%: {'✓ PASS' if merchant_met else '✗ FAIL'} ({merchant_accuracy*100:.1f}%)")
    print(f"Date accuracy >= 95%: {'✓ PASS' if date_met else '✗ FAIL'} ({date_accuracy*100:.1f}%)")
    print(f"Total accuracy >= 95%: {'✓ PASS' if total_met else '✗ FAIL'} ({total_accuracy*100:.1f}%)")
    
    if merchant_met and date_met and total_met:
        print("\n🎉 All accuracy targets met!")
    else:
        print("\n⚠️  Some accuracy targets not met. Consider improving preprocessing or post-processing.")


if __name__ == "__main__":
    main()


"""
Test script for _reconcile_items_with_total function.
Tests the duplicate item detection and removal logic.
"""
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.receipt_postprocessor import _reconcile_items_with_total


def test_case_1_duplicate_removal():
    """Test case: Remove duplicate item that makes sum match total"""
    items = [
        {"description": "Item 1", "qty": 1, "unit_price": 10.0, "line_total": 10.0},
        {"description": "1x", "qty": 1, "unit_price": 4.90, "line_total": 4.90},  # Duplicate
        {"description": "Item 2", "qty": 2, "unit_price": 5.0, "line_total": 10.0},
    ]
    total_amount = 20.0  # Sum without duplicate = 20.0
    warnings = []
    
    result_items, confidence = _reconcile_items_with_total(items, total_amount, warnings, tolerance=0.05)
    
    print("Test Case 1: Duplicate Removal")
    print(f"  Original items: {len(items)}")
    print(f"  Result items: {len(result_items)}")
    print(f"  Confidence: {confidence}")
    print(f"  Warnings: {warnings}")
    print(f"  Expected: 2 items, confidence='high'")
    assert len(result_items) == 2, f"Expected 2 items, got {len(result_items)}"
    assert confidence == "high", f"Expected 'high' confidence, got '{confidence}'"
    assert any("auto_removed" in w for w in warnings), "Expected auto_removed warning"
    print("  ✓ PASSED\n")


def test_case_2_already_consistent():
    """Test case: Items already match total, no changes needed"""
    items = [
        {"description": "Item 1", "qty": 1, "unit_price": 10.0, "line_total": 10.0},
        {"description": "Item 2", "qty": 2, "unit_price": 5.0, "line_total": 10.0},
    ]
    total_amount = 20.0
    warnings = []
    
    result_items, confidence = _reconcile_items_with_total(items, total_amount, warnings, tolerance=0.05)
    
    print("Test Case 2: Already Consistent")
    print(f"  Original items: {len(items)}")
    print(f"  Result items: {len(result_items)}")
    print(f"  Confidence: {confidence}")
    print(f"  Warnings: {warnings}")
    print(f"  Expected: 2 items, confidence='high', no warnings")
    assert len(result_items) == 2, f"Expected 2 items, got {len(result_items)}"
    assert confidence == "high", f"Expected 'high' confidence, got '{confidence}'"
    assert len(warnings) == 0, f"Expected no warnings, got {warnings}"
    print("  ✓ PASSED\n")


def test_case_3_inconsistent_no_duplicate():
    """Test case: Inconsistent but no duplicate found"""
    items = [
        {"description": "Item 1", "qty": 1, "unit_price": 10.0, "line_total": 10.0},
        {"description": "Item 2", "qty": 2, "unit_price": 5.0, "line_total": 10.0},
    ]
    total_amount = 25.0  # Different from sum (20.0)
    warnings = []
    
    result_items, confidence = _reconcile_items_with_total(items, total_amount, warnings, tolerance=0.05)
    
    print("Test Case 3: Inconsistent, No Duplicate")
    print(f"  Original items: {len(items)}")
    print(f"  Result items: {len(result_items)}")
    print(f"  Confidence: {confidence}")
    print(f"  Warnings: {warnings}")
    print(f"  Expected: 2 items, confidence='low', inconsistency warning")
    assert len(result_items) == 2, f"Expected 2 items, got {len(result_items)}"
    assert confidence == "low", f"Expected 'low' confidence, got '{confidence}'"
    assert any("items_sum_inconsistent" in w for w in warnings), "Expected inconsistency warning"
    print("  ✓ PASSED\n")


def test_case_4_short_description_duplicate():
    """Test case: Duplicate with very short description"""
    items = [
        {"description": "Item 1", "qty": 1, "unit_price": 10.0, "line_total": 10.0},
        {"description": "2x", "qty": 1, "unit_price": 4.90, "line_total": 4.90},  # Short duplicate
        {"description": "Item 2", "qty": 2, "unit_price": 5.0, "line_total": 10.0},
    ]
    total_amount = 20.0
    warnings = []
    
    result_items, confidence = _reconcile_items_with_total(items, total_amount, warnings, tolerance=0.05)
    
    print("Test Case 4: Short Description Duplicate")
    print(f"  Original items: {len(items)}")
    print(f"  Result items: {len(result_items)}")
    print(f"  Confidence: {confidence}")
    print(f"  Warnings: {warnings}")
    print(f"  Expected: 2 items, confidence='high'")
    assert len(result_items) == 2, f"Expected 2 items, got {len(result_items)}"
    assert confidence == "high", f"Expected 'high' confidence, got '{confidence}'"
    print("  ✓ PASSED\n")


if __name__ == "__main__":
    print("=" * 60)
    print("Testing _reconcile_items_with_total function")
    print("=" * 60 + "\n")
    
    try:
        test_case_1_duplicate_removal()
        test_case_2_already_consistent()
        test_case_3_inconsistent_no_duplicate()
        test_case_4_short_description_duplicate()
        
        print("=" * 60)
        print("All tests PASSED! ✓")
        print("=" * 60)
    except AssertionError as e:
        print(f"\n❌ TEST FAILED: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


"""
Unit tests for fast_postprocess module.
Tests parsing of raw_text + anchors into structured ReceiptOut.
"""
import pytest
from app.services.fast_postprocess import build_receipt_from_fast
from app.schemas.receipt import ReceiptOut, ReceiptItem


# Sample UROKO receipt raw_text (from Postman)
UROKO_RAW_TEXT = """UROKO JAPANESE CUISINE SDN BHD
NO. 1, JALAN SETIA INDAH 13/4
TAMAN SETIA INDAH
81100 JOHOR BAHRU
JOHOR, MALAYSIA
TEL: 07-351 8888

Date: 20/03/2018 6:41:02 PM
Receipt No: 000001

Qty Description Price
1 KO NABE INANIWA UDON
UDON @ 24.00
1 GREEN TEA 1.00
1 GYOZA 5pcs @ 15.00 SR
1 GARLIC CHAHAN 8.00
4 Total : 46.00

Subtotal 46.00
GST (6%) 2.76
Grand Total 48.76"""


UROKO_ANCHORS = {
    "merchant_line": "UROKO JAPANESE CUISINE SDN BHD",
    "date_line": "Date: 20/03/2018 6:41:02 PM",
    "total_line": "Grand Total 48.76",
    "currency_line": None
}


def test_uroko_merchant_name():
    """Test that merchant_name is extracted correctly."""
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, UROKO_ANCHORS)
    
    assert receipt.merchant_name == "UROKO JAPANESE CUISINE SDN BHD"


def test_uroko_grand_total():
    """Test that grand_total is extracted correctly."""
    # Update anchors to match new raw_text
    anchors = {
        "merchant_line": "UROKO JAPANESE CUISINE SDN BHD",
        "date_line": "Date: 20/03/2018 6:41:02 PM",
        "total_line": "Grand Total 48.76",
        "currency_line": None
    }
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, anchors)
    
    assert receipt.total_amount is not None
    assert receipt.total_amount == 48.76


def test_uroko_items_count():
    """Test that exactly 4 items are parsed (totals lines excluded)."""
    anchors = {
        "merchant_line": "UROKO JAPANESE CUISINE SDN BHD",
        "date_line": "Date: 20/03/2018 6:41:02 PM",
        "total_line": "Grand Total 48.76",
        "currency_line": None
    }
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, anchors)
    
    # Should have exactly 4 items: KO NABE, GREEN TEA, GYOZA, GARLIC CHAHAN
    assert len(receipt.items) == 4


def test_uroko_green_tea_item():
    """Test that GREEN TEA item is parsed correctly with line_total == 1.00."""
    anchors = {
        "merchant_line": "UROKO JAPANESE CUISINE SDN BHD",
        "date_line": "Date: 20/03/2018 6:41:02 PM",
        "total_line": "Grand Total 48.76",
        "currency_line": None
    }
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, anchors)
    
    green_tea_items = [item for item in receipt.items if "GREEN TEA" in item.description.upper()]
    assert len(green_tea_items) > 0
    
    green_tea = green_tea_items[0]
    assert green_tea.qty == 1
    assert green_tea.line_total == 1.00, f"Expected 1.00, got {green_tea.line_total}"


def test_uroko_purchase_date():
    """Test that purchase_date is parsed correctly."""
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, UROKO_ANCHORS)
    
    # Should parse "20/03/2018 6:41:02 PM" to ISO format
    assert receipt.purchase_date is not None
    assert "2018-03-20" in receipt.purchase_date
    assert receipt.parsed_date is not None
    assert "2018-03-20" in receipt.parsed_date


def test_uroko_date_raw():
    """Test that date_raw is preserved."""
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, UROKO_ANCHORS)
    
    assert receipt.date_raw == "Date: 20/03/2018 6:41:02 PM"


def test_uroko_all_items():
    """Test that all 4 expected items are present and totals line is excluded."""
    anchors = {
        "merchant_line": "UROKO JAPANESE CUISINE SDN BHD",
        "date_line": "Date: 20/03/2018 6:41:02 PM",
        "total_line": "Grand Total 48.76",
        "currency_line": None
    }
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, anchors)
    
    item_descriptions = [item.description.upper() for item in receipt.items]
    
    # Check all 4 items are present
    assert any("KO NABE" in desc or "UDON" in desc for desc in item_descriptions)
    assert any("GREEN TEA" in desc for desc in item_descriptions)
    assert any("GYOZA" in desc for desc in item_descriptions)
    assert any("GARLIC" in desc or "CHAHAN" in desc for desc in item_descriptions)
    
    # Ensure "4 Total : 46.00" is NOT included as an item
    assert not any("4 TOTAL" in desc or "TOTAL :" in desc for desc in item_descriptions)
    
    # Should have exactly 4 items
    assert len(receipt.items) == 4


def test_uroko_gyoza_item():
    """Test that GYOZA item is parsed correctly with line_total == 15.00."""
    anchors = {
        "merchant_line": "UROKO JAPANESE CUISINE SDN BHD",
        "date_line": "Date: 20/03/2018 6:41:02 PM",
        "total_line": "Grand Total 48.76",
        "currency_line": None
    }
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, anchors)
    
    gyoza_items = [item for item in receipt.items if "GYOZA" in item.description.upper()]
    assert len(gyoza_items) > 0
    
    gyoza = gyoza_items[0]
    assert gyoza.qty == 1
    assert gyoza.unit_price == 15.00, f"Expected unit_price 15.00, got {gyoza.unit_price}"
    assert gyoza.line_total == 15.00, f"Expected line_total 15.00, got {gyoza.line_total}"


def test_uroko_wrapped_udon():
    """Test that wrapped line 'UDON @ 24.00' is appended to previous item."""
    anchors = {
        "merchant_line": "UROKO JAPANESE CUISINE SDN BHD",
        "date_line": "Date: 20/03/2018 6:41:02 PM",
        "total_line": "Grand Total 48.76",
        "currency_line": None
    }
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, anchors)
    
    # Find KO NABE item
    ko_nabe_items = [item for item in receipt.items if "KO NABE" in item.description.upper() or "UDON" in item.description.upper()]
    assert len(ko_nabe_items) > 0
    
    ko_nabe = ko_nabe_items[0]
    # Description should include both lines
    assert "KO NABE" in ko_nabe.description.upper()
    assert "UDON" in ko_nabe.description.upper()
    assert ko_nabe.unit_price == 24.00, f"Expected unit_price 24.00, got {ko_nabe.unit_price}"


def test_uroko_currency():
    """Test currency detection (should be None or detected from text)."""
    receipt = build_receipt_from_fast(UROKO_RAW_TEXT, UROKO_ANCHORS)
    
    # Currency might be detected or None - both are acceptable
    assert receipt.currency is None or isinstance(receipt.currency, str)


def test_empty_raw_text():
    """Test handling of empty raw_text."""
    receipt = build_receipt_from_fast("", {})
    
    assert receipt.merchant_name is None
    assert len(receipt.items) == 0
    assert receipt.total_amount is None


def test_merchant_fallback():
    """Test merchant name fallback to first non-empty line."""
    raw_text = """SOME STORE NAME
Address line
More info"""
    
    anchors = {"merchant_line": None}
    receipt = build_receipt_from_fast(raw_text, anchors)
    
    assert receipt.merchant_name == "SOME STORE NAME"


def test_date_parsing_formats():
    """Test various date formats."""
    # Format: dd/MM/yyyy
    raw_text = "Date: 15/12/2023"
    anchors = {"date_line": "Date: 15/12/2023"}
    receipt = build_receipt_from_fast(raw_text, anchors)
    assert receipt.parsed_date is not None
    assert "2023-12-15" in receipt.parsed_date
    
    # Format: dd/MM/yyyy hh:mm
    raw_text = "Date: 15/12/2023 14:30"
    anchors = {"date_line": "Date: 15/12/2023 14:30"}
    receipt = build_receipt_from_fast(raw_text, anchors)
    assert receipt.parsed_date is not None
    assert "2023-12-15" in receipt.parsed_date


def test_total_extraction():
    """Test total extraction from various formats."""
    # Test "Total: 53.00"
    anchors = {"total_line": "Total: 53.00"}
    receipt = build_receipt_from_fast("Some text", anchors)
    assert receipt.total_amount == 53.00
    
    # Test "RM 100.00"
    anchors = {"total_line": "RM 100.00"}
    receipt = build_receipt_from_fast("Some text", anchors)
    assert receipt.total_amount == 100.00
    
    # Test "Grand Total 56.18"
    anchors = {"total_line": "Grand Total 56.18"}
    receipt = build_receipt_from_fast("Some text", anchors)
    assert receipt.total_amount == 56.18


def test_currency_detection():
    """Test currency detection."""
    # Test RM
    raw_text = "Total RM 100.00"
    anchors = {"total_line": "Total RM 100.00"}
    receipt = build_receipt_from_fast(raw_text, anchors)
    assert receipt.currency == "RM"
    
    # Test SR
    raw_text = "Total SR 50.00"
    anchors = {"total_line": "Total SR 50.00"}
    receipt = build_receipt_from_fast(raw_text, anchors)
    assert receipt.currency == "SR"
    
    # Test USD
    raw_text = "Total $ 25.00"
    anchors = {"total_line": "Total $ 25.00"}
    receipt = build_receipt_from_fast(raw_text, anchors)
    assert receipt.currency == "USD"


def test_items_with_unit_price():
    """Test items with @ unit_price pattern."""
    raw_text = """Qty Description Price
2 ITEM @ 24.00 48.00"""
    
    anchors = {}
    receipt = build_receipt_from_fast(raw_text, anchors)
    
    assert len(receipt.items) > 0
    item = receipt.items[0]
    assert item.qty == 2
    assert item.unit_price == 24.00
    assert item.line_total == 48.00


def test_wrapped_descriptions():
    """Test handling of wrapped item descriptions."""
    raw_text = """Qty Description Price
1 VERY LONG ITEM DESCRIPTION
   THAT WRAPS TO NEXT LINE 10.00"""
    
    anchors = {}
    receipt = build_receipt_from_fast(raw_text, anchors)
    
    # Should handle wrapped descriptions
    assert len(receipt.items) > 0
    # Description might be combined or separate - both acceptable


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


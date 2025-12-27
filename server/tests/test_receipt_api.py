"""
Tests for the receipt parsing API.
"""
import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock
import json

from app.main import app
from app.models import Receipt, ReceiptItem, ReceiptPayment


client = TestClient(app)


def test_health_check():
    """Test the health check endpoint."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "version" in data


def test_upload_page():
    """Test that the upload page loads."""
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


@patch("app.services.local_llm_client.extract_structured_receipt_from_ocr")
@patch("app.services.ocr_local.extract_ocr_text_from_image_bytes")
def test_parse_receipt_valid(mock_ocr, mock_llm):
    """Test parsing a receipt with valid arithmetic."""
    # Mock OCR to return raw text
    mock_ocr.return_value = "Test Store\nItem 1 x2 $50.00\nTotal: $110.00"
    
    # Mock Local LLM response
    mock_llm.return_value = {
        "merchant_name": "Test Store",
        "date": "2024-01-15",
        "currency": "USD",
        "subtotal": 100.00,
        "tax": 10.00,
        "service_charge": 0.00,
        "total": 110.00,
        "items": [
            {
                "description": "Item 1",
                "qty": 2.0,
                "unit_price": 50.00,
                "line_total": 100.00
            }
        ],
        "payments": [
            {
                "method": "Credit Card",
                "amount": 110.00,
                "last4": "1234"
            }
        ],
        "raw_text": "Test Store\nItem 1 x2 $50.00\nTotal: $110.00"
    }
    
    # Create a test image file
    test_image = b"fake_image_data"
    
    response = client.post(
        "/api/parse",
        files={"files": ("test_receipt.png", test_image, "image/png")}
    )
    
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    
    receipt = data[0]
    assert receipt["merchant_name"] == "Test Store"
    assert receipt["valid"] is True
    assert len(receipt["warnings"]) == 0
    assert receipt["confidence"] == 1.0
    assert len(receipt["items"]) == 1


@patch("app.services.local_llm_client.extract_structured_receipt_from_ocr")
@patch("app.services.ocr_local.extract_ocr_text_from_image_bytes")
def test_parse_receipt_invalid_arithmetic(mock_ocr, mock_llm):
    """Test parsing a receipt with arithmetic mismatch."""
    # Mock OCR to return raw text
    mock_ocr.return_value = "Test Store\nItem 1 x2 $50.00\nTotal: $150.00"
    
    # Mock Local LLM response with arithmetic error
    mock_llm.return_value = {
        "merchant_name": "Test Store",
        "subtotal": 100.00,
        "tax": 10.00,
        "service_charge": 0.00,
        "total": 150.00,  # Doesn't match subtotal + tax
        "items": [
            {
                "description": "Item 1",
                "qty": 2.0,
                "unit_price": 50.00,
                "line_total": 100.00
            }
        ],
        "payments": [],
        "raw_text": "Test Store"
    }
    
    test_image = b"fake_image_data"
    
    response = client.post(
        "/api/parse",
        files={"files": ("test_receipt.png", test_image, "image/png")}
    )
    
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    
    receipt = data[0]
    assert receipt["valid"] is False
    assert len(receipt["warnings"]) > 0
    assert receipt["confidence"] == 0.6
    assert "does not match total" in receipt["warnings"][0]


@patch("app.services.local_llm_client.extract_structured_receipt_from_ocr")
@patch("app.services.ocr_local.extract_ocr_text_from_image_bytes")
def test_parse_multiple_receipts(mock_ocr, mock_llm):
    """Test parsing multiple receipts at once."""
    # Mock OCR to return different raw texts
    mock_ocr.side_effect = [
        "Store 1\nItem A\nTotal: $50.00",
        "Store 2\nItem B\nTotal: $75.00"
    ]
    
    # Mock Local LLM to return different results
    mock_responses = [
        {
            "merchant_name": "Store 1",
            "total": 50.00,
            "items": [{"description": "Item A"}],
            "payments": []
        },
        {
            "merchant_name": "Store 2",
            "total": 75.00,
            "items": [{"description": "Item B"}],
            "payments": []
        }
    ]
    
    mock_llm.side_effect = mock_responses
    
    test_images = [
        ("receipt1.png", b"fake_image_1", "image/png"),
        ("receipt2.png", b"fake_image_2", "image/png")
    ]
    
    response = client.post(
        "/api/parse",
        files=[("files", img) for img in test_images]
    )
    
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[0]["merchant_name"] == "Store 1"
    assert data[1]["merchant_name"] == "Store 2"


@patch("app.services.local_llm_client.extract_structured_receipt_from_ocr")
@patch("app.services.ocr_local.extract_ocr_text_from_image_bytes")
def test_currency_inference(mock_ocr, mock_llm):
    """Test that currency is inferred from raw text."""
    # Mock OCR to return text with $ symbol
    mock_ocr.return_value = "Test Store\nItem 1\nTotal: $100.00"
    
    # Mock Local LLM response
    mock_llm.return_value = {
        "merchant_name": "Test Store",
        "total": 100.00,
        "items": [{"description": "Item 1"}],
        "payments": [],
        "raw_text": "Test Store\nItem 1\nTotal: $100.00"  # Contains $ symbol
    }
    
    test_image = b"fake_image_data"
    
    response = client.post(
        "/api/parse",
        files={"files": ("test_receipt.png", test_image, "image/png")}
    )
    
    assert response.status_code == 200
    data = response.json()
    assert data[0]["currency"] == "USD"


def test_validation_logic():
    """Test the validation logic directly."""
    from app.services.validation import validate_receipt
    
    # Test valid receipt
    valid_raw = {
        "subtotal": 100.00,
        "tax": 10.00,
        "service_charge": 0.00,
        "total": 110.00,
        "items": [
            {
                "description": "Item 1",
                "qty": 2.0,
                "unit_price": 50.00,
                "line_total": 100.00
            }
        ],
        "payments": []
    }
    
    receipt = validate_receipt(valid_raw)
    assert receipt.valid is True
    assert len(receipt.warnings) == 0
    
    # Test invalid receipt
    invalid_raw = {
        "subtotal": 100.00,
        "tax": 10.00,
        "service_charge": 0.00,
        "total": 200.00,  # Mismatch
        "items": [],
        "payments": []
    }
    
    receipt = validate_receipt(invalid_raw)
    assert receipt.valid is False
    assert len(receipt.warnings) > 0


def test_promote_summary_lines_to_totals():
    """Test that summary lines (subtotal/tax/total) are promoted from items to top-level fields."""
    from app.services.receipt_postprocessor import promote_summary_lines_to_totals
    
    # Test case: receipt with "Total RM Incl. of GST" as an item
    receipt = {
        "items": [
            {
                "description": "Item 1",
                "qty": 1.0,
                "unit_price": 10.00,
                "line_total": 10.00
            },
            {
                "description": "Total RM Incl. of GST  12.15",
                "qty": None,
                "unit_price": None,
                "line_total": 12.15
            },
            {
                "description": "Another Item",
                "qty": 1.0,
                "unit_price": 2.15,
                "line_total": 2.15
            }
        ],
        "subtotal": None,
        "tax": None,
        "total": None,
        "raw_subtotal_text": None,
        "raw_tax_text": None,
        "raw_total_text": None
    }
    
    # Call the function
    promote_summary_lines_to_totals(receipt)
    
    # Verify that total was set
    assert receipt["total"] == 12.15
    assert receipt["raw_total_text"] == "Total RM Incl. of GST  12.15"
    
    # Verify that the summary line was removed from items
    assert len(receipt["items"]) == 2
    item_descriptions = [item["description"] for item in receipt["items"]]
    assert "Total RM Incl. of GST  12.15" not in item_descriptions
    assert "Item 1" in item_descriptions
    assert "Another Item" in item_descriptions
    
    # Test case: receipt with subtotal and tax lines
    receipt2 = {
        "items": [
            {
                "description": "Product A",
                "qty": 2.0,
                "unit_price": 5.00,
                "line_total": 10.00
            },
            {
                "description": "Subtotal",
                "qty": None,
                "unit_price": None,
                "line_total": 10.00
            },
            {
                "description": "GST",
                "qty": None,
                "unit_price": None,
                "line_total": 0.60
            }
        ],
        "subtotal": None,
        "tax": None,
        "total": None,
        "raw_subtotal_text": None,
        "raw_tax_text": None,
        "raw_total_text": None
    }
    
    promote_summary_lines_to_totals(receipt2)
    
    # Verify subtotal and tax were set
    assert receipt2["subtotal"] == 10.00
    assert receipt2["raw_subtotal_text"] == "Subtotal"
    assert receipt2["tax"] == 0.60
    assert receipt2["raw_tax_text"] == "GST"
    
    # Verify summary lines were removed
    assert len(receipt2["items"]) == 1
    assert receipt2["items"][0]["description"] == "Product A"
    
    # Test case: existing values should not be overwritten
    receipt3 = {
        "items": [
            {
                "description": "Total RM Incl. of GST  20.00",
                "line_total": 20.00
            }
        ],
        "total": 15.00,  # Already set
        "raw_total_text": "Existing total text"
    }
    
    promote_summary_lines_to_totals(receipt3)
    
    # Should not overwrite existing values
    assert receipt3["total"] == 15.00
    assert receipt3["raw_total_text"] == "Existing total text"
    
    # But the item should still be removed
    assert len(receipt3["items"]) == 0

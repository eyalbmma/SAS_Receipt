"""
API routes for receipt parsing and management.
"""
import json
import logging
import hashlib
import time
import asyncio
from typing import List, Dict, Any, Optional, Tuple, Union
from datetime import datetime
from time import perf_counter
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException, status, Query
from fastapi.encoders import jsonable_encoder
from starlette.responses import JSONResponse
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.core.config import Settings, get_settings
from app.core.security import get_or_create_user_by_phone
from app.models.user import User
from app.models.receipt import Receipt
from app.schemas.receipt import ReceiptOut, ReceiptItem, ReceiptAnchors, ReceiptFastOut, UsageOut, ParseReceiptsResponse, ParseError
from app.services.openai_client import parse_receipt_with_vision, ImageContrastTooLowError
from app.services.usage_service import can_process_new_receipt, increment_usage_for_user
from app.services import logging_service
from app.services.receipt_postprocessor import safe_to_float

# TEMP DEBUG: Show which file is loaded
print("[TEMP DEBUG] __file__=", __file__)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["receipts"])

# Concurrency limit for parallel processing
PARALLEL_CONCURRENCY_LIMIT = 2


async def _process_single_file(
    file: UploadFile,
    user: User,
    settings: Settings,
    semaphore: asyncio.Semaphore,
    parse_mode: str = "vision",
) -> Dict[str, Any]:
    """
    Process a single receipt file: read, hash, duplicate check, preprocess, OpenAI, postprocess.
    Returns result dict with timing info and either receipt data or error.
    
    DB operations (insert/commit) are done AFTER gather in the main function.
    """
    filename = file.filename or "unknown"
    file_start = time.time()
    timings = {}
    
    async with semaphore:
        try:
            # 1. Read file
            read_start = perf_counter()
            image_bytes = await file.read()
            timings["read"] = perf_counter() - read_start
            logger.debug(f"[TIMING] {filename} read: {timings['read']:.3f}s")
            
            # 2. Compute hash
            hash_start = perf_counter()
            image_hash = hashlib.sha256(image_bytes).hexdigest()
            timings["hash"] = perf_counter() - hash_start
            logger.debug(f"[TIMING] {filename} hash: {timings['hash']:.3f}s")
            
            # 3. Duplicate check (with new DB session - not shared)
            dup_start = perf_counter()
            db_check = SessionLocal()
            try:
                existing_receipt = db_check.query(Receipt).filter(
                    Receipt.user_id == user.id,
                    Receipt.image_hash == image_hash,
                    Receipt.duplicate_of_id.is_(None),
                ).first()
            finally:
                db_check.close()
            timings["dup_query"] = perf_counter() - dup_start
            logger.debug(f"[TIMING] {filename} dup_query: {timings['dup_query']:.3f}s")
            
            # 4. Cache hit - return early
            if existing_receipt:
                logger.debug(f"[DEBUG] cache hit for image_hash={image_hash[:16]}...")
                
                # Parse cached data
                cached_data = json.loads(existing_receipt.raw_json) if existing_receipt.raw_json else {}
                
                # Re-run postprocess on cached receipt
                if existing_receipt.raw_text:
                    from app.services.receipt_postprocessor import postprocess_receipt
                    cached_receipt_dict = cached_data.copy()
                    cached_receipt_dict["raw_text"] = existing_receipt.raw_text
                    cached_receipt_dict = postprocess_receipt(cached_receipt_dict)
                    cached_data = cached_receipt_dict
                
                # Build receipt items
                items_list = cached_data.get("items", [])
                if isinstance(items_list, list):
                    receipt_items = [
                        ReceiptItem(
                            description=item.get("description", ""),
                            qty=item.get("qty"),
                            unit_price=item.get("unit_price"),
                            line_total=item.get("line_total"),
                            original_line=item.get("original_line"),
                            low_confidence=item.get("low_confidence"),
                        )
                        for item in items_list
                    ]
                else:
                    receipt_items = _parse_items_from_json(existing_receipt.raw_json)
                
                existing_original_filename = (
                    existing_receipt.original_filename
                    or existing_receipt.uploaded_filename
                )
                
                receipt_out = ReceiptOut(
                    id=existing_receipt.id,
                    merchant_name=existing_receipt.merchant_name,
                    purchase_date=existing_receipt.purchase_date,
                    date_raw=cached_data.get("date_raw"),
                    parsed_date=cached_data.get("parsed_date"),
                    total_amount=existing_receipt.total_amount,
                    currency=existing_receipt.currency,
                    category=existing_receipt.category,
                    items=receipt_items,
                    raw_text=existing_receipt.raw_text,
                    warnings=cached_data.get("warnings", []),
                    confidence=cached_data.get("confidence"),
                    created_at=existing_receipt.created_at.isoformat() if existing_receipt.created_at else None,
                    source="cache",
                    status="duplicate",
                    original_filename=filename,
                    is_duplicate=True,
                    duplicate_of=existing_receipt.id,
                    existing_receipt_id=existing_receipt.id,
                    existing_filename=existing_original_filename,
                    raw_subtotal_text=cached_data.get("raw_subtotal_text"),
                    raw_total_text=cached_data.get("raw_total_text"),
                    raw_tax_text=cached_data.get("raw_tax_text"),
                    low_confidence=cached_data.get("low_confidence"),
                    needs_manual_review=cached_data.get("needs_manual_review", False),
                    review_reason=cached_data.get("review_reason"),
                )
                
                timings["total_file"] = time.time() - file_start
                logger.info(
                    f"[TIMING] {filename} total_file: {timings['total_file']:.3f}s "
                    f"(read={timings['read']:.3f}s, hash={timings['hash']:.3f}s, "
                    f"dup_query={timings['dup_query']:.3f}s, cache_hit)"
                )
                
                return {
                    "type": "cache_hit",
                    "filename": filename,
                    "receipt_out": receipt_out,
                    "existing_receipt": existing_receipt,
                    "image_hash": image_hash,
                    "timings": timings,
                }
            
            # 5. Check free limit
            if not can_process_new_receipt(user, settings):
                timings["total_file"] = time.time() - file_start
                return {
                    "type": "error",
                    "filename": filename,
                    "error": ParseError(
                        filename=filename,
                        error_message=f"Free limit reached ({settings.FREE_RECEIPT_LIFETIME_LIMIT} receipts). This is a demo free tier."
                    ),
                    "timings": timings,
                }
            
            # 6. Preprocess (timing inside parse_receipt_with_vision)
            # 7. OpenAI call (timing inside parse_receipt_with_vision)
            # 8. Postprocess (timing inside parse_receipt_with_vision)
            openai_start = perf_counter()
            try:
                # Note: parse_receipt_with_vision does preprocess + OpenAI + postprocess
                # We pass db=None to skip DB logging inside (will do after gather)
                # Get parse_mode from outer scope (passed to _process_single_file)
                receipts_json = await parse_receipt_with_vision(
                    image_bytes=image_bytes,
                    settings=settings,
                    db=None,  # Skip DB logging - will do after gather
                    user=user,
                    filename=filename,
                    parse_mode=parse_mode
                )
                
                # Extract timings from receipt metadata (set by parse_receipt_with_vision)
                if receipts_json and len(receipts_json) > 0:
                    receipt_timings = receipts_json[0].pop("_timings", {})
                    timings["preprocess"] = receipt_timings.get("preprocess", 0.0)
                    timings["openai"] = receipt_timings.get("openai", 0.0)
                    timings["postprocess"] = receipt_timings.get("postprocess", 0.0)
                else:
                    timings["openai"] = perf_counter() - openai_start
                    
            except ImageContrastTooLowError as e:
                timings["openai"] = perf_counter() - openai_start
                timings["total_file"] = time.time() - file_start
                logger.info(
                    f"[TIMING] {filename} total_file: {timings['total_file']:.3f}s "
                    f"(read={timings['read']:.3f}s, hash={timings['hash']:.3f}s, "
                    f"dup_query={timings['dup_query']:.3f}s, openai={timings.get('openai', 0):.3f}s, "
                    f"error=low_contrast)"
                )
                return {
                    "type": "error",
                    "filename": filename,
                    "error": ParseError(
                        filename=filename,
                        error_message=f"The image '{filename}' is too faded / low-contrast (contrast={e.contrast:.2f}) for reliable reading. Please upload a clearer photo or a higher-quality scan.",
                        code="image_contrast_too_low",
                        details={"measured_contrast": e.contrast}
                    ),
                    "timings": timings,
                }
            
            # Validate receipts
            if not receipts_json or len(receipts_json) == 0:
                raise ValueError(f"No receipts parsed from {filename}. OpenAI returned empty result.")
            
            timings["total_file"] = time.time() - file_start
            logger.info(
                f"[TIMING] {filename} total_file: {timings['total_file']:.3f}s "
                f"(read={timings['read']:.3f}s, hash={timings['hash']:.3f}s, "
                f"dup_query={timings['dup_query']:.3f}s, openai={timings['openai']:.3f}s)"
            )
            
            return {
                "type": "success",
                "filename": filename,
                "receipts_json": receipts_json,
                "image_hash": image_hash,
                "timings": timings,
            }
            
        except Exception as exc:
            timings["total_file"] = time.time() - file_start
            logger.exception(f"Error processing file {filename}")
            logger.info(
                f"[TIMING] {filename} total_file: {timings['total_file']:.3f}s (error)"
            )
            return {
                "type": "error",
                "filename": filename,
                "error": ParseError(
                    filename=filename,
                    error_message="Failed to process this receipt. The error was logged."
                ),
                "exception": exc,
                "timings": timings,
            }


@router.post("/receipts/parse", response_model=ParseReceiptsResponse, status_code=status.HTTP_200_OK)
async def parse_receipts(
    files: List[UploadFile] = File(...),
    debug_timings: int = Query(0, description="Set to 1 to include timing breakdown in response"),
    parse_mode: str = Query("vision", description="Parse mode: 'vision' for full receipt, 'fast' for minimal schema"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: User = Depends(get_or_create_user_by_phone)
):
    """
    Parse multiple receipt images using OpenAI Vision API.
    
    Args:
        files: List of receipt image files to parse
    
    - Sends images directly to OpenAI Vision API
    - Checks for duplicate images (by hash)
    - Enforces 10 receipt lifetime free limit per user
    - Stores results in SQLite database
    - Processes files in parallel with concurrency limit=2
    
    Returns:
        JSON object with "receipts" (list of parsed ReceiptOut objects) and "errors" (list of error objects)
    """
    print(f"[HIT] parse_receipts debug_timings={debug_timings}")
    
    # Performance timing instrumentation
    t_total_start = perf_counter()
    t_request_parse = perf_counter()  # FastAPI already parsed, minimal overhead
    
    request_start = time.time()
    started_at = datetime.utcnow()
    total_files = len(files)
    
    # Initialize variables for finally block
    receipts: List[Union[ReceiptOut, ReceiptFastOut]] = []
    errors: List[ParseError] = []
    processed_files = 0
    results = []
    receipt_to_result_idx: List[int] = []  # Map receipt index to result index for timings
    timing_agg = {
        "read": 0.0,
        "hash": 0.0,
        "dup_query": 0.0,
        "preprocess": 0.0,
        "openai": 0.0,
        "postprocess": 0.0,
    }
    t_parallel_start = t_parallel_end = t_db_start = t_db_end = t_response_start = t_response_end = t_total_end = None
    http_status = status.HTTP_200_OK
    payload = {}
    
    try:
    
        # Process files in parallel with concurrency limit
        t_parallel_start = perf_counter()
        semaphore = asyncio.Semaphore(PARALLEL_CONCURRENCY_LIMIT)
        tasks = [_process_single_file(file, user, settings, semaphore, parse_mode) for file in files]
        results = await asyncio.gather(*tasks)
        t_parallel_end = perf_counter()
        
        # Now process results sequentially for DB operations
        t_db_start = perf_counter()
        
        for result_idx, result in enumerate(results):
            filename = result["filename"]
            
            try:
                if result["type"] == "cache_hit":
                    # Cache hit - log to DB and add to receipts
                    receipt_out = result["receipt_out"]
                    existing_receipt = result["existing_receipt"]
                    
                    # Log cache hit for analytics
                    from app.models.logs import OpenAIRequestLog
                    db_commit_start = time.time()
                    try:
                        user_phone = getattr(user, "external_id", None) if user else None
                        cache_log = OpenAIRequestLog(
                            user_id=user.id if user else None,
                            user_phone=user_phone,
                            filename=filename,
                            model=settings.OPENAI_VISION_MODEL,
                            endpoint="responses",
                            status="cache_hit",
                            http_status_code=200,
                            prompt_tokens=0,
                            completion_tokens=0,
                            total_tokens=0,
                            usd_cost=0.0,
                            response_snippet=None,
                        )
                        db.add(cache_log)
                        db.commit()
                        db_commit_time = time.time() - db_commit_start
                        logger.debug(f"[TIMING] {filename} db_commit: {db_commit_time:.3f}s")
                    except Exception as log_err:
                        logger.exception("Failed to log cache hit", exc_info=log_err)
                        db.rollback()
                    
                    receipts.append(receipt_out)
                    receipt_to_result_idx.append(result_idx)  # Track which result this receipt came from
                    processed_files += 1
                    continue
                    
                elif result["type"] == "error":
                    # Error case - log and add to errors
                    error = result["error"]
                    errors.append(error)
                    
                    # Log error if exception provided
                    if "exception" in result:
                        logger.error("RECEIPT PARSE FAILED", exc_info=True)
                        logging_service.log_error(
                            db=db,
                            user=user,
                            filename=filename,
                            error=result["exception"],
                            parse_mode=parse_mode,
                        )
                    continue
                    
                elif result["type"] == "success":
                    # Success - process receipts and save to DB
                    receipts_json = result["receipts_json"]
                    image_hash = result["image_hash"]
                    source_label = "openai"
                    
                    logger.debug(f"Parsed {len(receipts_json)} receipt(s) from {filename}")
                    
                    # FAST mode: return FAST results as-is without wrapping into ReceiptOut
                    if parse_mode == "fast":
                        # FAST mode returns minimal schema (raw_text, anchors, low_confidence, mode) only
                        # Do NOT wrap into ReceiptOut, do NOT write to DB, do NOT add extra fields
                        for fast_result in receipts_json:
                            # Create ReceiptFastOut with only FAST fields
                            anchors_dict = fast_result.get("anchors", {
                                "merchant_line": None,
                                "date_line": None,
                                "total_line": None,
                                "currency_line": None
                            })
                            receipt_fast = ReceiptFastOut(
                                raw_text=fast_result.get("raw_text", ""),
                                low_confidence=fast_result.get("low_confidence", False),
                                anchors=ReceiptAnchors(**anchors_dict) if anchors_dict else None,
                                mode="fast",
                            )
                            receipts.append(receipt_fast)
                        processed_files += 1
                        continue
                    
                    # Extract OpenAI usage info from first receipt (if available) for logging
                    openai_usage_info = None
                    if receipts_json and len(receipts_json) > 0:
                        openai_usage_info = receipts_json[0].pop("_openai_usage", None)
                    
                    # Log OpenAI request to DB (after gather, sequential)
                    if openai_usage_info:
                        from app.models.logs import OpenAIRequestLog
                        db_log_start = time.time()
                        try:
                            user_phone = getattr(user, "external_id", None) if user else None
                            log = OpenAIRequestLog(
                                user_id=user.id if user else None,
                                user_phone=user_phone,
                                filename=filename,
                                model=settings.OPENAI_VISION_MODEL,
                                endpoint="responses",
                                status="success",
                                http_status_code=200,
                                prompt_tokens=openai_usage_info.get("prompt_tokens"),
                                completion_tokens=openai_usage_info.get("completion_tokens"),
                                total_tokens=openai_usage_info.get("total_tokens"),
                                usd_cost=openai_usage_info.get("usd_cost"),
                                response_snippet=openai_usage_info.get("response_snippet"),
                            )
                            db.add(log)
                            db.commit()
                            db_log_time = time.time() - db_log_start
                            logger.debug(f"[TIMING] {filename} db_log: {db_log_time:.3f}s")
                        except Exception as log_err:
                            logger.exception("Failed to log OpenAI request", exc_info=log_err)
                            db.rollback()
                    
                    # Process each receipt from the JSON response (VISION mode only)
                    for idx, receipt_dict in enumerate(receipts_json):
                        # DEBUG: Log what we received from parse_receipt_with_vision
                        items_count = len(receipt_dict.get("items", []))
                        logger.debug(f"[DEBUG] routes_receipts: receipt_dict[{idx}] has {items_count} items")
                        if items_count > 0:
                            first_item = receipt_dict.get("items", [])[0]
                            logger.debug(f"[DEBUG] routes_receipts: first_item = {{description={first_item.get('description', '')[:50]}..., qty={first_item.get('qty')}, unit_price={first_item.get('unit_price')}, line_total={first_item.get('line_total')}}}")
                        
                        merchant_name = receipt_dict.get("merchant_name")
                        purchase_date = receipt_dict.get("purchase_date")
                        
                        # New fields for numeric correction
                        raw_subtotal_text = receipt_dict.get("raw_subtotal_text")
                        raw_total_text = receipt_dict.get("raw_total_text")
                        raw_tax_text = receipt_dict.get("raw_tax_text")
                        
                        # Select which field to use as total_amount based on raw text labels
                        subtotal = receipt_dict.get("subtotal")
                        total = receipt_dict.get("total")
                        raw_subtotal_upper = (raw_subtotal_text or "").upper()
                        raw_total_upper = (raw_total_text or "").upper()
                        
                        # Special case: if raw_subtotal_text contains "TOTAL AMOUNT" and raw_total_text contains "NET TOTAL",
                        # use subtotal as the display total (e.g., 29.jpg: "Total Amount: $8.50" should be used instead of "Net Total: $9.34")
                        if "TOTAL AMOUNT" in raw_subtotal_upper and "NET TOTAL" in raw_total_upper:
                            display_total_raw = subtotal if subtotal is not None else (receipt_dict.get("total_amount") or total)
                        else:
                            # Default: prefer total_amount, fallback to total (backward compat)
                            display_total_raw = receipt_dict.get("total_amount")
                            if display_total_raw is None:
                                display_total_raw = total
                        
                        # Convert to float safely (handles strings like "RM7.42" or "RM 21.60")
                        total_amount = safe_to_float(display_total_raw)
                        
                        currency = receipt_dict.get("currency")
                        category = receipt_dict.get("category")
                        raw_text = receipt_dict.get("raw_text")
                        warnings = receipt_dict.get("warnings", [])
                        confidence = receipt_dict.get("confidence")
                        date_raw = receipt_dict.get("date_raw")
                        parsed_date = receipt_dict.get("parsed_date")
                        low_confidence = receipt_dict.get("low_confidence")

                        # Store raw JSON for this specific receipt object (should already be postprocessed)
                        raw_json_str = json.dumps(receipt_dict)
                        logger.debug(f"[DEBUG] routes_receipts: saving raw_json with {items_count} items to DB")

                        # For now, only persist the first receipt per image to the DB,
                        # but still return all receipts in the response.
                        if idx == 0:
                            db_commit_start = time.time()
                            new_receipt = Receipt(
                                user_id=user.id,
                                image_hash=image_hash,
                                uploaded_filename=filename,
                                original_filename=filename,
                                duplicate_of_id=None,
                                merchant_name=merchant_name,
                                purchase_date=purchase_date,
                                total_amount=total_amount,  # Now guaranteed to be float or None
                                currency=currency,
                                category=category,
                                raw_json=raw_json_str,
                                raw_text=raw_text,
                            )
                            db.add(new_receipt)
                            db.commit()
                            db.refresh(new_receipt)
                            db_commit_time = time.time() - db_commit_start
                            logger.debug(f"[TIMING] {filename} db_commit: {db_commit_time:.3f}s")

                            logger.debug(f"Created receipt ID {new_receipt.id} for {filename} (merchant: {merchant_name})")

                            # Increment usage counter once per processed image
                            increment_usage_for_user(db, user, processed_count=1)

                            created_at_str = new_receipt.created_at.isoformat() if new_receipt.created_at else None
                            receipt_out = ReceiptOut(
                                id=new_receipt.id,
                                merchant_name=new_receipt.merchant_name,
                                purchase_date=parsed_date or purchase_date,
                                date_raw=date_raw,
                                parsed_date=parsed_date,
                                total_amount=total_amount,
                                currency=new_receipt.currency,
                                category=new_receipt.category,
                                items=_parse_items_from_json(raw_json_str),
                                raw_text=raw_text,
                                warnings=warnings,
                                confidence=confidence,
                                created_at=created_at_str,
                                source=source_label,
                                status="ok",
                                original_filename=filename,
                                is_duplicate=False,
                                duplicate_of=None,
                                existing_receipt_id=None,
                                existing_filename=None,
                                raw_subtotal_text=raw_subtotal_text,
                                raw_total_text=raw_total_text,
                                raw_tax_text=raw_tax_text,
                                low_confidence=low_confidence,
                                needs_manual_review=receipt_dict.get("needs_manual_review", False),
                                review_reason=receipt_dict.get("review_reason"),
                            )
                        else:
                            # Additional receipts from the same image are not persisted yet,
                            # but are still returned in the API response.
                            receipt_out = ReceiptOut(
                                id=None,
                                merchant_name=merchant_name,
                                purchase_date=parsed_date or purchase_date,
                                date_raw=date_raw,
                                parsed_date=parsed_date,
                                total_amount=total_amount,
                                currency=currency,
                                category=category,
                                items=_parse_items_from_json(raw_json_str),
                                raw_text=raw_text,
                                warnings=warnings,
                                confidence=confidence,
                                created_at=None,
                                source=source_label,
                                status="ok",
                                original_filename=filename,
                                is_duplicate=False,
                                duplicate_of=None,
                                existing_receipt_id=None,
                                existing_filename=None,
                                raw_subtotal_text=raw_subtotal_text,
                                raw_total_text=raw_total_text,
                                raw_tax_text=raw_tax_text,
                                low_confidence=low_confidence,
                                needs_manual_review=receipt_dict.get("needs_manual_review", False),
                                review_reason=receipt_dict.get("review_reason"),
                            )

                        receipts.append(receipt_out)
                        receipt_to_result_idx.append(result_idx)  # Track which result this receipt came from
                    
                    # Increment processed_files counter after successful processing
                    processed_files += 1
                else:
                    logger.warning(f"Unknown result type: {result.get('type')} for {filename}")
                
            except Exception as exc:
                # Log error and add to errors list, but continue processing other files
                logger.error("RECEIPT PARSE FAILED", exc_info=True)
                logger.exception("Error processing result for file %s", filename)
                logging_service.log_error(
                    db=db,
                    user=user,
                    filename=filename,
                    error=exc,
                    parse_mode=parse_mode,
                )
                errors.append(ParseError(
                    filename=filename,
                    error_message="Failed to process this receipt. The error was logged."
                ))
        
        t_db_end = perf_counter()
        
        # Build response
        t_response_start = perf_counter()
        
        # Log summary before returning
        logger.info(
            "[ParseReceipts] Processed %d files, success=%d, errors=%d",
            total_files, len(receipts), len(errors),
        )
        
        # Aggregate timings from parallel processing
        for result in results:
            if "timings" in result:
                timing_agg["read"] += result["timings"].get("read", 0.0)
                timing_agg["hash"] += result["timings"].get("hash", 0.0)
                timing_agg["dup_query"] += result["timings"].get("dup_query", 0.0)
                timing_agg["preprocess"] += result["timings"].get("preprocess", 0.0)
                timing_agg["openai"] += result["timings"].get("openai", 0.0)
                timing_agg["postprocess"] += result["timings"].get("postprocess", 0.0)
        
        t_response_end = perf_counter()
        t_total_end = perf_counter()
        
        # Calculate stage timings for response (needed for debug_timings)
        request_parse_time = (t_parallel_start - t_request_parse) if (t_parallel_start is not None and t_request_parse is not None) else 0.0
        upload_time = 0.0  # FastAPI handles upload, minimal overhead
        db_time = (t_db_end - t_db_start) if (t_db_end is not None and t_db_start is not None) else 0.0
        response_time = (t_response_end - t_response_start) if (t_response_end is not None and t_response_start is not None) else 0.0
        total_time = (t_total_end - t_total_start) if (t_total_end is not None and t_total_start is not None) else 0.0
        
        # Calculate final metrics
        finished_at = datetime.utcnow()
        processing_time_seconds = (finished_at - started_at).total_seconds()
        error_count = len(errors)
        
        response_data = ParseReceiptsResponse(
            receipts=receipts,
            errors=errors,
            total_files=total_files,
            processed_files=processed_files,
            error_count=error_count,
            started_at=started_at,
            finished_at=finished_at,
            processing_time_seconds=processing_time_seconds,
        )
        
        # Determine HTTP status code
        # If all errors are image_contrast_too_low and no receipts were processed, return 422
        http_status = status.HTTP_200_OK
        if error_count > 0 and len(receipts) == 0:
            all_low_contrast = all(
                err.code == "image_contrast_too_low" for err in errors if err.code
            )
            if all_low_contrast:
                http_status = status.HTTP_422_UNPROCESSABLE_ENTITY
        
        # Use jsonable_encoder to handle datetime serialization
        receipt_dicts = []
        for receipt in receipts:
            receipt_dict = receipt.model_dump()
            receipt_dicts.append(receipt_dict)
        
        payload = {
            "receipts": receipt_dicts,
            "errors": [error.model_dump() for error in errors],
            "total_files": total_files,
            "processed_files": processed_files,
            "error_count": error_count,
            "started_at": started_at,
            "finished_at": finished_at,
            "processing_time_seconds": processing_time_seconds,
        }
        
        # Add timings to response if debug_timings=1
        if debug_timings == 1:
            print(f"[DEBUG] Adding timings to response. total_time={total_time:.2f}")
            payload["timings"] = {
                "total": round(total_time, 2),
                "request_parse": round(request_parse_time, 2),
                "upload": round(upload_time, 2),
                "read": round(timing_agg["read"], 2),
                "hash": round(timing_agg["hash"], 2),
                "dup_query": round(timing_agg["dup_query"], 2),
                "preprocess": round(timing_agg["preprocess"], 2),
                "openai": round(timing_agg["openai"], 2),
                "postprocess": round(timing_agg["postprocess"], 2),
                "db": round(db_time, 2),
                "response": round(response_time, 2),
            }
            
            # Add per-receipt timings if available
            for i, receipt_dict in enumerate(receipt_dicts):
                # Map receipt to its corresponding result using receipt_to_result_idx
                if i < len(receipt_to_result_idx):
                    result_idx = receipt_to_result_idx[i]
                    if result_idx < len(results):
                        result = results[result_idx]
                        if "timings" in result:
                            receipt_dict["timings"] = {
                                "read": round(result["timings"].get("read", 0.0), 2),
                                "hash": round(result["timings"].get("hash", 0.0), 2),
                                "dup_query": round(result["timings"].get("dup_query", 0.0), 2),
                                "preprocess": round(result["timings"].get("preprocess", 0.0), 2),
                                "openai": round(result["timings"].get("openai", 0.0), 2),
                                "postprocess": round(result["timings"].get("postprocess", 0.0), 2),
                                "total_file": round(result["timings"].get("total_file", 0.0), 2),
                            }
            payload["receipts"] = receipt_dicts
            print(f"[DEBUG] Payload keys after adding timings: {list(payload.keys())}")
            if "timings" in payload:
                print(f"[DEBUG] Timings added: {payload['timings']}")
        
        return JSONResponse(
            content=jsonable_encoder(payload),
            status_code=http_status
        )
    finally:
        print("[FINALLY] parse_receipts")
        # TEMP DEBUG: Always print TIMING summary even if exception occurs
        # Update timings if they weren't set (exception occurred)
        if t_response_end is None:
            t_response_end = perf_counter()
        if t_total_end is None:
            t_total_end = perf_counter()
        if t_db_end is None:
            t_db_end = perf_counter()
        if t_parallel_end is None:
            t_parallel_end = perf_counter()
        if t_parallel_start is None:
            t_parallel_start = perf_counter()
        
        # Calculate stage timings (use 0.0 as fallback if not set)
        request_parse_time = (t_parallel_start - t_request_parse) if t_parallel_start is not None else 0.0
        upload_time = 0.0  # FastAPI handles upload, minimal overhead
        parallel_time = (t_parallel_end - t_parallel_start) if (t_parallel_end is not None and t_parallel_start is not None) else 0.0
        db_time = (t_db_end - t_db_start) if (t_db_end is not None and t_db_start is not None) else 0.0
        response_time = (t_response_end - t_response_start) if (t_response_end is not None and t_response_start is not None) else 0.0
        total_time = (t_total_end - t_total_start) if (t_total_end is not None) else 0.0
        
        # Print single summary line using print() so it always appears
        print(
            "[TEMP DEBUG] [TIMING] TOTAL=%.2fs | request_parse=%.2fs | upload=%.2fs | read=%.2fs | hash=%.2fs | "
            "dup_query=%.2fs | preprocess=%.2fs | openai=%.2fs | postprocess=%.2fs | db=%.2fs | response=%.2fs" % (
                total_time,
                request_parse_time,
                upload_time,
                timing_agg["read"],
                timing_agg["hash"],
                timing_agg["dup_query"],
                timing_agg["preprocess"],
                timing_agg["openai"],
                timing_agg["postprocess"],
                db_time,
                response_time,
            ),
            flush=True
        )
        
        total_secs = time.time() - request_start
        print(f"[TEMP DEBUG] [TIMING] Total parse_receipts request time: {total_secs:.2f} seconds", flush=True)


@router.get("/receipts", response_model=List[ReceiptOut])
async def get_receipts(
    limit: int = 50,
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user_by_phone)
):
    """
    Get the last N receipts for the current user.
    
    Args:
        limit: Maximum number of receipts to return (default 50)
        
    Returns:
        List of ReceiptOut objects ordered by created_at DESC
    """
    receipts = (
        db.query(Receipt)
        .filter(
            Receipt.user_id == user.id,
            Receipt.duplicate_of_id.is_(None),  # Only show original receipts
        )
        .order_by(Receipt.created_at.desc())
        .limit(limit)
        .all()
    )
    
    results = []
    for receipt in receipts:
        # Parse warnings and confidence from receipt's raw_json
        cached_data = json.loads(receipt.raw_json) if receipt.raw_json else {}
        original_filename = receipt.original_filename or receipt.uploaded_filename
        receipt_out = ReceiptOut(
            id=receipt.id,
            merchant_name=receipt.merchant_name,
            purchase_date=receipt.purchase_date,
            date_raw=cached_data.get("date_raw"),
            parsed_date=cached_data.get("parsed_date"),
            total_amount=receipt.total_amount,
            currency=receipt.currency,
            category=receipt.category,
            items=_parse_items_from_json(receipt.raw_json),
            raw_text=receipt.raw_text,
            warnings=cached_data.get("warnings", []),
            confidence=cached_data.get("confidence"),
            created_at=receipt.created_at.isoformat() if receipt.created_at else None,
            source=None,  # Source is not stored in DB, so set to None for existing receipts
            status="ok",
            original_filename=original_filename,
            is_duplicate=False,
            duplicate_of=None,
            existing_receipt_id=None,
            existing_filename=None,
            raw_subtotal_text=cached_data.get("raw_subtotal_text"),
            raw_total_text=cached_data.get("raw_total_text"),
            raw_tax_text=cached_data.get("raw_tax_text"),
            low_confidence=cached_data.get("low_confidence"),
            needs_manual_review=cached_data.get("needs_manual_review", False),
            review_reason=cached_data.get("review_reason"),
        )
        results.append(receipt_out)
    
    logger.info("[GetReceipts] Returning %d receipts", len(results))
    
    return results


@router.get("/usage", response_model=UsageOut)
async def get_usage(
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user_by_phone),
    settings: Settings = Depends(get_settings)
):
    """
    Get usage information for the current user.
    
    Returns:
        UsageOut with plan, used receipts, limit, and remaining
    """
    free_limit = settings.FREE_RECEIPT_LIFETIME_LIMIT
    used = user.free_receipts_used
    remaining = max(0, free_limit - used)
    
    return UsageOut(
        plan=user.plan,
        free_receipts_used=used,
        free_limit=free_limit,
        remaining_free=remaining
    )


@router.post("/receipt/parse")
async def parse_receipt_minimal(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings)
):
    """
    Minimal fast endpoint for parsing a single receipt.
    
    - Accepts one image file only
    - Uses VISION_RECEIPT_FAST_PROMPT
    - No DB, users, logging, or post-processing
    - Optimized for speed (max width 1024, quality 70)
    - Returns: raw_text, anchors, low_confidence, timings
    
    Goal: <10 seconds end-to-end response time.
    """
    import base64
    import cv2
    import numpy as np
    import httpx
    from openai import OpenAI
    from app.services.prompt_templates import VISION_RECEIPT_FAST_PROMPT
    
    filename = file.filename or "unknown"
    logger.info(f"[MIN_PARSE] Starting parse_receipt_minimal for file: {filename}")
    
    total_start = perf_counter()
    timings = {}
    
    try:
        # 1. Read file
        read_start = perf_counter()
        image_bytes = await file.read()
        timings["read"] = perf_counter() - read_start
        
        # 2. Minimal preprocessing (optimized for speed)
        preprocess_start = perf_counter()
        
        # Decode image
        np_arr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        if img is None:
            raise HTTPException(status_code=400, detail="Invalid image file")
        
        # Resize if needed (max width 1024 for speed)
        h, w = img.shape[:2]
        MAX_WIDTH_FAST = 1024
        if w > MAX_WIDTH_FAST:
            scale = MAX_WIDTH_FAST / w
            img = cv2.resize(
                img,
                (int(w * scale), int(h * scale)),
                interpolation=cv2.INTER_AREA
            )
        
        # Encode as JPEG with quality 70 (faster than 90)
        encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), 70]
        ok, buf = cv2.imencode(".jpg", img, encode_params)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to encode image")
        
        preprocessed_bytes = buf.tobytes()
        timings["preprocess"] = perf_counter() - preprocess_start
        
        # 3. Convert to base64
        image_base64 = base64.b64encode(preprocessed_bytes).decode("utf-8")
        
        # 4. Call OpenAI Vision API
        openai_start = perf_counter()
        timeout_config = httpx.Timeout(connect=10.0, read=60.0, write=60.0, pool=60.0)


        client = OpenAI(api_key=settings.OPENAI_API_KEY, timeout=timeout_config)
        logger.info(f"[MIN_PARSE] About to call client.responses.create() for {filename}")
        response = client.responses.create(
            model=settings.OPENAI_VISION_MODEL,
            input=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": VISION_RECEIPT_FAST_PROMPT,
                        },
                        {
                            "type": "input_image",
                            "image_url": f"data:image/jpeg;base64,{image_base64}",
                        },
                    ],
                },
            ],
            max_output_tokens=settings.OPENAI_VISION_MAX_OUTPUT_TOKENS,
        )
        logger.info(f"[MIN_PARSE] client.responses.create() returned for {filename}")
        timings["openai"] = perf_counter() - openai_start
        
        # 5. Parse response
        parse_start = perf_counter()
        if not response.output or len(response.output) == 0 or not response.output[0].content or len(response.output[0].content) == 0:
            raise HTTPException(status_code=502, detail="OpenAI returned empty output")
        response_text = response.output[0].content[0].text.strip()
        logger.info(f"[MIN_PARSE] Extracted response_text for {filename}, length={len(response_text)}")
        
        # Clean markdown if present
        text = response_text.replace("```json", "").replace("```", "").strip()
        
        # Parse JSON object
        fast_result = json.loads(text)
        logger.info(f"[MIN_PARSE] json.loads() succeeded for {filename}")
        
        # STEP 1: After json.loads()
        import time
        print(f"[TEMP DEBUG] STEP 1 START: After json.loads(), timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 1 START: After json.loads(), timestamp={time.time()}")
        
        # Validate and normalize FAST schema
        if not isinstance(fast_result, dict):
            raise ValueError("Response is not a dict")
        
        # Ensure required fields
        result = {
            "raw_text": fast_result.get("raw_text", ""),
            "anchors": fast_result.get("anchors", {
                "merchant_line": None,
                "date_line": None,
                "total_line": None,
                "currency_line": None
            }),
            "low_confidence": fast_result.get("low_confidence", False)
        }
        
        # Ensure anchors has all required keys
        required_anchors = ["merchant_line", "date_line", "total_line", "currency_line"]
        for key in required_anchors:
            if key not in result["anchors"]:
                result["anchors"][key] = None
        
        print(f"[TEMP DEBUG] STEP 1 END: Normalized result dict, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 1 END: Normalized result dict, timestamp={time.time()}")
        
        timings["parse"] = perf_counter() - parse_start
        
        # 6. Post-process: convert raw_text + anchors to structured receipt
        postprocess_start = perf_counter()
        print(f"[TEMP DEBUG] STEP 2 START: About to import fast_postprocess, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 2 START: About to import fast_postprocess, timestamp={time.time()}")
        from app.services.fast_postprocess import build_receipt_from_fast
        print(f"[TEMP DEBUG] STEP 2 MID: Imported fast_postprocess, about to call build_receipt_from_fast, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 2 MID: Imported fast_postprocess, about to call build_receipt_from_fast, timestamp={time.time()}")
        
        receipt = build_receipt_from_fast(
            raw_text=result["raw_text"],
            anchors=result["anchors"]
        )
        print(f"[TEMP DEBUG] STEP 2 END: build_receipt_from_fast returned, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 2 END: build_receipt_from_fast returned, timestamp={time.time()}")
        timings["post_process"] = perf_counter() - postprocess_start
        
        timings["total"] = perf_counter() - total_start
        
        # 7. Return response with receipt
        print(f"[TEMP DEBUG] STEP 3 START: About to build return dict, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 3 START: About to build return dict, timestamp={time.time()}")
        
        print(f"[TEMP DEBUG] STEP 3 MID: About to access receipt.merchant_name, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 3 MID: About to access receipt.merchant_name, timestamp={time.time()}")
        merchant_name_val = receipt.merchant_name
        print(f"[TEMP DEBUG] STEP 3 MID: Got merchant_name, about to access purchase_date, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 3 MID: Got merchant_name, about to access purchase_date, timestamp={time.time()}")
        purchase_date_val = receipt.purchase_date
        print(f"[TEMP DEBUG] STEP 3 MID: Got purchase_date, about to access currency, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 3 MID: Got purchase_date, about to access currency, timestamp={time.time()}")
        currency_val = receipt.currency
        print(f"[TEMP DEBUG] STEP 3 MID: Got currency, about to access total_amount, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 3 MID: Got currency, about to access total_amount, timestamp={time.time()}")
        total_amount_val = receipt.total_amount
        print(f"[TEMP DEBUG] STEP 3 MID: Got total_amount, about to access items, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 3 MID: Got total_amount, about to access items, timestamp={time.time()}")
        items_list = receipt.items
        print(f"[TEMP DEBUG] STEP 3 MID: Got items list (len={len(items_list)}), about to call model_dump(), timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 3 MID: Got items list (len={len(items_list)}), about to call model_dump(), timestamp={time.time()}")
        
        items_dumped = [item.model_dump() for item in items_list]
        print(f"[TEMP DEBUG] STEP 3 MID: Called model_dump() on all items, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 3 MID: Called model_dump() on all items, timestamp={time.time()}")
        
        return_dict = {
            "raw_text": result["raw_text"],
            "anchors": result["anchors"],
            "low_confidence": result["low_confidence"],
            "receipt": {
                "merchant_name": merchant_name_val,
                "purchase_date": purchase_date_val,
                "currency": currency_val,
                "total_amount": total_amount_val,
                "items": items_dumped,
            },
            "timings": {
                "read": round(timings["read"], 3),
                "preprocess": round(timings["preprocess"], 3),
                "openai": round(timings["openai"], 3),
                "parse": round(timings["parse"], 3),
                "post_process": round(timings["post_process"], 3),
                "total": round(timings["total"], 3),
            }
        }
        print(f"[TEMP DEBUG] STEP 3 END: Built return dict, about to return, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] STEP 3 END: Built return dict, about to return, timestamp={time.time()}")
        
        return return_dict
        
    except json.JSONDecodeError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to parse OpenAI response: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Processing failed: {str(e)}"
        )


def _parse_items_from_json(raw_json: str) -> List[ReceiptItem]:
    """
    Helper function to parse items from raw JSON string.
    
    Args:
        raw_json: JSON string from Receipt.raw_json
        
    Returns:
        List of ReceiptItem objects
    """
    if not raw_json:
        return []
    
    try:
        data = json.loads(raw_json)

        # Handle both single-receipt dict and list-of-receipts structures.
        if isinstance(data, dict):
            items = data.get("items", [])
        elif isinstance(data, list):
            # If it's a list of receipts, merge all items into one flat list.
            items = []
            for receipt in data:
                if isinstance(receipt, dict):
                    items.extend(receipt.get("items", []))
        else:
            return []

        return [
            ReceiptItem(
                description=item.get("description", ""),
                qty=item.get("qty"),
                unit_price=item.get("unit_price"),
                line_total=item.get("line_total"),
                original_line=item.get("original_line"),
                low_confidence=item.get("low_confidence"),
            )
            for item in items
        ]
    except (json.JSONDecodeError, KeyError, TypeError):
        return []


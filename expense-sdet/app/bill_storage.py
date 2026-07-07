"""Persists uploaded bill images to disk, linked to the uploader, with
validation applied at the save point rather than just the UI layer."""
import os
import uuid
from app.models import BillImage
from app.service import ServiceError

ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg"}
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB

STORAGE_DIR = os.path.join(os.path.dirname(__file__), "..", "storage", "uploaded_bills")


def validate_upload(filename: str, file_bytes: bytes) -> None:
    ext = os.path.splitext(filename.lower())[1]
    if ext not in ALLOWED_EXTENSIONS:
        raise ServiceError(422, f"Unsupported file type '{ext}' - only PNG/JPG bills are accepted")
    if len(file_bytes) == 0:
        raise ServiceError(422, "Uploaded file is empty")
    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        raise ServiceError(422, f"File too large ({len(file_bytes)} bytes) - max {MAX_FILE_SIZE_BYTES} bytes")


def persist_uploaded_bill(file_bytes: bytes, original_filename: str) -> str:
    """Validates and saves bytes to permanent storage with a unique filename."""
    validate_upload(original_filename, file_bytes)
    os.makedirs(STORAGE_DIR, exist_ok=True)
    ext = os.path.splitext(original_filename.lower())[1]
    unique_name = f"{uuid.uuid4().hex}{ext}"
    full_path = os.path.join(STORAGE_DIR, unique_name)
    with open(full_path, "wb") as f:
        f.write(file_bytes)
    return full_path


def record_bill_image(db, file_path: str, uploaded_by: int, extracted_merchant: str,
                       extracted_total: float, expense_id: str = None) -> BillImage:
    record = BillImage(
        file_path=file_path,
        uploaded_by=uploaded_by,
        extracted_merchant=extracted_merchant,
        extracted_total=extracted_total,
        expense_id=expense_id,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record

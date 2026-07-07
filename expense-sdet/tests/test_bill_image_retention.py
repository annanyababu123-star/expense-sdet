import os
import pytest
from app.bill_storage import persist_uploaded_bill, record_bill_image, validate_upload
from app.service import ServiceError
from app.database import SessionLocal
from app.models import BillImage, User, Role


@pytest.fixture
def sample_image_bytes():
    sample_path = os.path.join(
        os.path.dirname(__file__), "..", "assets", "sample_bills", "01_clean_cafe_receipt.png"
    )
    with open(sample_path, "rb") as f:
        return f.read()


def test_valid_upload_is_persisted_to_disk(sample_image_bytes):
    path = persist_uploaded_bill(sample_image_bytes, "my_receipt.png")
    assert os.path.exists(path)
    with open(path, "rb") as f:
        assert f.read() == sample_image_bytes


def test_two_uploads_never_overwrite_each_other(sample_image_bytes):
    path1 = persist_uploaded_bill(sample_image_bytes, "receipt.png")
    path2 = persist_uploaded_bill(sample_image_bytes, "receipt.png")
    assert path1 != path2
    assert os.path.exists(path1)
    assert os.path.exists(path2)


def test_rejects_disallowed_file_extension(sample_image_bytes):
    with pytest.raises(ServiceError) as exc_info:
        validate_upload("malicious.exe", sample_image_bytes)
    assert exc_info.value.status_code == 422


def test_rejects_empty_file():
    with pytest.raises(ServiceError):
        validate_upload("empty.png", b"")


def test_rejects_oversized_file():
    huge_bytes = b"0" * (6 * 1024 * 1024)  # 6MB, over the 5MB limit
    with pytest.raises(ServiceError):
        validate_upload("huge.png", huge_bytes)


def test_bill_image_record_links_uploader_and_expense(db, seed, sample_image_bytes):
    path = persist_uploaded_bill(sample_image_bytes, "receipt.png")
    employee = db.query(User).filter(User.username == "eng_employee").first()

    record = record_bill_image(
        db, path, uploaded_by=employee.id,
        extracted_merchant="CHAI POINT CAFE", extracted_total=346.50,
        expense_id=None,
    )

    assert record.uploaded_by == employee.id
    assert record.extracted_merchant == "CHAI POINT CAFE"
    assert record.extracted_total == 346.50

    # Confirm it's actually queryable back out, linked to the right user
    fetched = db.query(BillImage).filter(BillImage.id == record.id).first()
    assert fetched.uploaded_by == employee.id

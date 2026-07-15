"""Pure cursor encode/decode tests — no DB."""

import uuid
from datetime import UTC, datetime

import pytest

from app.workflows.cursor import InvalidCursorError, decode_cursor, encode_cursor


def test_cursor_roundtrip() -> None:
    created_at = datetime(2026, 1, 1, tzinfo=UTC)
    row_id = uuid.uuid4()
    cursor = encode_cursor(created_at, row_id)
    decoded_created_at, decoded_id = decode_cursor(cursor)
    assert decoded_created_at == created_at
    assert decoded_id == row_id


def test_cursor_is_opaque_not_plaintext() -> None:
    cursor = encode_cursor(datetime(2026, 1, 1, tzinfo=UTC), uuid.uuid4())
    assert "2026" not in cursor


def test_malformed_cursor_rejected() -> None:
    with pytest.raises(InvalidCursorError):
        decode_cursor("not-valid-base64!!!")


def test_tampered_cursor_rejected() -> None:
    cursor = encode_cursor(datetime(2026, 1, 1, tzinfo=UTC), uuid.uuid4())
    with pytest.raises(InvalidCursorError):
        decode_cursor(cursor + "not-base64!!")

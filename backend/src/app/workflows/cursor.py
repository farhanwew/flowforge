"""Opaque keyset-pagination cursor: (created_at, id). Pure — no DB. Composite
because `created_at` alone isn't unique across rows (two inserts in the same
millisecond are possible), so `id` is the tiebreaker that makes the keyset
predicate exact — no skipped or duplicated rows under concurrent inserts.
`created_at` was chosen over `runs.started_at` specifically because
`started_at` is nullable (pending runs) and non-unique; see
Prompts/04-workflow-crud.md."""

import base64
import binascii
import json
import uuid
from datetime import datetime


class InvalidCursorError(Exception):
    """The cursor string is malformed or was tampered with. The router maps
    this to a 400 — never let a bad cursor silently produce a wrong page."""


def encode_cursor(created_at: datetime, row_id: uuid.UUID) -> str:
    payload = json.dumps({"created_at": created_at.isoformat(), "id": str(row_id)})
    return base64.urlsafe_b64encode(payload.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        # validate=True (only on the base b64decode, urlsafe_b64decode
        # doesn't expose it): without it, decoding silently discards
        # characters outside the base64 alphabet instead of rejecting them,
        # so a cursor with garbage appended/injected would decode
        # "successfully" using only its still-valid prefix.
        payload = json.loads(
            base64.b64decode(cursor.encode(), altchars=b"-_", validate=True)
        )
        return datetime.fromisoformat(payload["created_at"]), uuid.UUID(payload["id"])
    except (ValueError, KeyError, TypeError, binascii.Error) as exc:
        raise InvalidCursorError(str(exc)) from exc

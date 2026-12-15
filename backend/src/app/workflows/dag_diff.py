"""Canonicalized DAG comparison — pure, no DB. Key-reordering in a client's
PATCH body must not mint a spurious new version, so comparison happens on a
canonical (sorted-key) JSON encoding, not raw dict `==` against
insertion-order-sensitive JSON."""

import hashlib
import json


def canonical_hash(dag_definition: dict) -> str:
    canonical = json.dumps(dag_definition, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def dag_changed(old: dict, new: dict) -> bool:
    return canonical_hash(old) != canonical_hash(new)

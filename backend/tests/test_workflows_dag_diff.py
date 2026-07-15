from app.workflows.dag_diff import canonical_hash, dag_changed


def test_identical_dags_not_changed() -> None:
    dag = {"name": "x", "steps": [{"id": "a", "type": "delay"}]}
    assert not dag_changed(dag, dag)


def test_key_reordering_is_not_a_change() -> None:
    """Canonicalization means a client re-serializing the same DAG with keys
    in a different order must not mint a spurious new version."""
    a = {"name": "x", "timeout_ms": 1000, "steps": []}
    b = {"timeout_ms": 1000, "steps": [], "name": "x"}
    assert not dag_changed(a, b)
    assert canonical_hash(a) == canonical_hash(b)


def test_real_content_change_is_detected() -> None:
    a = {"name": "x", "steps": []}
    b = {"name": "y", "steps": []}
    assert dag_changed(a, b)

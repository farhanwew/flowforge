"""Pure-function tests for the DAG parser/validator — no DB, no async. Every
rejection case named in Prompts/02-dag-engine.md gets its own test so a
regression in any one of them fails a specific, named test."""

import pytest

from app.engine import DAGValidationError, parse_and_validate

VALID_DAG = {
    "name": "sample",
    "timeout_ms": 60000,
    "steps": [
        {"id": "a", "type": "http", "depends_on": [], "config": {"url": "https://x.test"}},
        {"id": "b", "type": "delay", "depends_on": ["a"], "config": {"duration_ms": 100}},
    ],
}


def test_valid_dag_parses() -> None:
    dag = parse_and_validate(VALID_DAG)
    assert dag.name == "sample"
    assert [s.id for s in dag.steps] == ["a", "b"]


def test_rejects_malformed_json_shape() -> None:
    with pytest.raises(DAGValidationError):
        parse_and_validate({"name": "bad"})  # missing required 'steps'


def test_rejects_unknown_step_type() -> None:
    bad = {
        "name": "bad",
        "steps": [{"id": "a", "type": "carrier_pigeon", "depends_on": [], "config": {}}],
    }
    with pytest.raises(DAGValidationError):
        parse_and_validate(bad)


def test_rejects_duplicate_step_id() -> None:
    bad = {
        "name": "bad",
        "steps": [
            {"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
            {"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
        ],
    }
    with pytest.raises(DAGValidationError, match="duplicate"):
        parse_and_validate(bad)


def test_rejects_reference_to_missing_step() -> None:
    bad = {
        "name": "bad",
        "steps": [
            {"id": "a", "type": "delay", "depends_on": ["ghost"], "config": {"duration_ms": 1}},
        ],
    }
    with pytest.raises(DAGValidationError, match="unknown step"):
        parse_and_validate(bad)


def test_rejects_cycle() -> None:
    bad = {
        "name": "bad",
        "steps": [
            {"id": "a", "type": "delay", "depends_on": ["b"], "config": {"duration_ms": 1}},
            {"id": "b", "type": "delay", "depends_on": ["a"], "config": {"duration_ms": 1}},
        ],
    }
    with pytest.raises(DAGValidationError, match="cycle"):
        parse_and_validate(bad)


def test_rejects_config_mismatched_with_step_type() -> None:
    # "delay" requires duration_ms; giving it an http-shaped config must fail.
    bad = {
        "name": "bad",
        "steps": [{"id": "a", "type": "delay", "depends_on": [], "config": {"url": "x"}}],
    }
    with pytest.raises(DAGValidationError, match="invalid config"):
        parse_and_validate(bad)


def test_accepts_conditional_and_script_step_shapes() -> None:
    dag_json = {
        "name": "branching",
        "steps": [
            {"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
            {
                "id": "branch",
                "type": "conditional",
                "depends_on": ["a"],
                "config": {"expression": "True", "if_true": ["yes"], "if_false": ["no"]},
            },
            {"id": "yes", "type": "script", "depends_on": ["branch"],
             "config": {"expression": "1"}},
            {"id": "no", "type": "script", "depends_on": ["branch"],
             "config": {"expression": "0"}},
        ],
    }
    dag = parse_and_validate(dag_json)
    assert len(dag.steps) == 4

from app.engine.schema import DAGDefinition
from app.engine.toposort import topological_order


def test_deterministic_order_for_diamond_dag() -> None:
    # a -> b, a -> c, b -> d, c -> d  (diamond shape)
    dag = DAGDefinition.model_validate(
        {
            "name": "diamond",
            "steps": [
                {"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
                {"id": "b", "type": "delay", "depends_on": ["a"], "config": {"duration_ms": 1}},
                {"id": "c", "type": "delay", "depends_on": ["a"], "config": {"duration_ms": 1}},
                {"id": "d", "type": "delay", "depends_on": ["b", "c"],
                 "config": {"duration_ms": 1}},
            ],
        }
    )

    order = topological_order(dag)

    assert order[0] == "a"
    assert order[-1] == "d"
    assert order.index("b") < order.index("d")
    assert order.index("c") < order.index("d")
    # Ties (b, c both ready after a) are broken alphabetically — deterministic.
    assert order == ["a", "b", "c", "d"]

    # Running it again on the same DAG gives the identical order.
    assert topological_order(dag) == order


def test_orphan_nodes_run_independently() -> None:
    dag = DAGDefinition.model_validate(
        {
            "name": "orphan",
            "steps": [
                {"id": "isolated", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
                {"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
                {"id": "b", "type": "delay", "depends_on": ["a"], "config": {"duration_ms": 1}},
            ],
        }
    )
    order = topological_order(dag)
    assert set(order) == {"isolated", "a", "b"}
    assert order.index("a") < order.index("b")

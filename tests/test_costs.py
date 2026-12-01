from reviewer.agent import normalise_run_costs


def test_resumed_sdk_cost_is_counted_once_and_fresh_session_is_independent():
    runs = [{"session_id": "a", "cost_usd": 0.1},
            {"session_id": "a", "cost_usd": 0.13},
            {"session_id": "b", "cost_usd": 0.05},
            {"session_id": "a", "cost_usd": 0.14}]
    normalise_run_costs(runs)
    assert [r["cost_usd"] for r in runs] == [0.1, 0.03, 0.05, 0.01]
    assert [r["session_total_cost_usd"] for r in runs] == [0.1, 0.13, 0.05, 0.14]
    original = [dict(r) for r in runs]
    normalise_run_costs(runs)
    assert runs == original

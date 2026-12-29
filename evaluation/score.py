"""Strict deterministic scoring. The consuming runner verifies citations externally."""


def score(row, answer, validated_ids=None):
    """Compare one decoded reader output to one gold row. Invalid fields fail closed.

    None is for offline scoring only. For a gated evaluation pass the iterable
    of citation IDs whose evidence checks succeeded for this answer.
    """
    if not isinstance(answer, dict) or set(answer) != {"choice", "citations"}:
        answer = {}
    correct = type(answer.get("choice")) is int and answer["choice"] == row["choice"]
    ids = answer.get("citations")
    valid_format = (isinstance(ids, list) and bool(ids)
                    and all(type(i) is str and i for i in ids)
                    and len(set(ids)) == len(ids))
    exact = valid_format and set(ids) == set(row["citations"])
    validated = valid_format and (
        validated_ids is None or
        (not isinstance(validated_ids, (str, bytes)) and set(ids) <= set(validated_ids))
    )
    return {"correct": correct, "exact_citations": exact, "validated": validated,
            "pass": correct and exact and validated}

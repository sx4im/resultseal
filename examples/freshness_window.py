"""Demonstrate the 60-second freshness window.

Run with ``python examples/freshness_window.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import resultseal

NOW = datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC)

CONTRACT = resultseal.load_contract(
    {
        "schema_version": "1",
        "claim_type": "found",
        "required_fields": ["customer_id", "name"],
        "freshness": {"mode": "max_age_seconds", "max_age_seconds": 60},
        "source_ref": "cache://customers",
        "target_ref": "customer:42",
    }
)


def evaluate_at(observed_at: datetime) -> resultseal.CheckResult:
    """Evaluate one complete cached customer record at the fixed reference clock."""
    raw = {
        "kind": "json",
        "source_ref": "cache://customers",
        "target_ref": "customer:42",
        "body": {"customer_id": "42", "name": "Ada Lovelace"},
        "observed_at": observed_at.isoformat().replace("+00:00", "Z"),
    }
    return resultseal.check(raw, CONTRACT, now=NOW)


CASES = {
    "exactly 60 seconds old": NOW - timedelta(seconds=60),
    "61 seconds old": NOW - timedelta(seconds=61),
    "future timestamp": NOW + timedelta(seconds=1),
}

OUTCOMES = {
    label: evaluate_at(observed_at)
    for label, observed_at in CASES.items()
}


if __name__ == "__main__":
    for label, result in OUTCOMES.items():
        print(
            f"{label}: decision={result.decision.value}, "
            f"truth_state={result.truth_state.value}, "
            f"reasons={','.join(result.reason_codes)}"
        )

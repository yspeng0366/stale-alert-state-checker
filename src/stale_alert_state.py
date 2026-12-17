"""Offline verdicts for whether an alert is based on stale state.

Pure functions only: no I/O, no network, no clock reads. The caller
supplies timestamps (epoch seconds, illustrative semantics) it already
has; this module only compares them.

Iron rule: missing or incomparable evidence is never ``stale_alert``.
Equality, and differences inside the clock-skew tolerance, count as
"not superseded" -- the alert stays a ``current_fault``.
"""
from __future__ import annotations

import math
from typing import Any

CURRENT_FAULT = "current_fault"
STALE_ALERT = "stale_alert"
SUPERSEDED_BY_RECOVERY = "superseded_by_recovery"
INSUFFICIENT_EVIDENCE = "insufficient_evidence"

VERDICTS = (
    CURRENT_FAULT,
    STALE_ALERT,
    SUPERSEDED_BY_RECOVERY,
    INSUFFICIENT_EVIDENCE,
)

_ALLOWED_FIELDS = frozenset({
    "alert_id",
    "target",
    "observed_at",
    "state_changed_at",
    "latest_healthy_at",
    "source_snapshot_at",
    "now",
})
_TIMESTAMP_FIELDS = (
    "observed_at",
    "state_changed_at",
    "latest_healthy_at",
    "source_snapshot_at",
    "now",
)


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


def _insufficient(reason: str) -> dict:
    return {"verdict": INSUFFICIENT_EVIDENCE, "reasons": [reason]}


def check_alert(
    record: Any,
    *,
    snapshot_max_age_seconds: float = 900,
    clock_skew_seconds: float = 5,
) -> dict:
    """Judge one alert record.

    Fields (all optional in shape, ``observed_at``/``now`` required in
    value): ``alert_id``/``target`` strings, and epoch-second
    timestamps ``observed_at`` (when the fault was observed),
    ``state_changed_at`` (target last recovered / migrated / was taken
    over), ``latest_healthy_at`` (latest healthy report for the same
    fault), ``source_snapshot_at`` (snapshot the alert was based on),
    ``now`` (judgement time). ``None`` means unknown.

    Returns ``{"verdict": ..., "reasons": [...]}``.
    """
    if not _is_finite_number(snapshot_max_age_seconds) \
            or snapshot_max_age_seconds < 0:
        return _insufficient("invalid snapshot_max_age_seconds")
    if not _is_finite_number(clock_skew_seconds) or clock_skew_seconds < 0:
        return _insufficient("invalid clock_skew_seconds")
    if not isinstance(record, dict):
        return _insufficient("record is not a dict")
    # Unexpected fields are refused without echoing their names: a caller
    # that pastes a secret into a record must not get it reflected back.
    if any(not isinstance(k, str) or k not in _ALLOWED_FIELDS for k in record):
        return _insufficient("record has unexpected fields")
    for key in ("alert_id", "target"):
        value = record.get(key)
        if value is not None and not isinstance(value, str):
            return _insufficient(f"{key} is not a string or None")
    for key in _TIMESTAMP_FIELDS:
        value = record.get(key)
        if value is not None and not _is_finite_number(value):
            return _insufficient(f"{key} is not a finite number or None")

    observed_at = record.get("observed_at")
    now = record.get("now")
    if observed_at is None or now is None:
        return _insufficient("observed_at and now are required")

    skew = clock_skew_seconds
    for key in _TIMESTAMP_FIELDS:
        value = record.get(key)
        if value is not None and value > now + skew:
            return _insufficient(f"{key} is in the future")

    state_changed_at = record.get("state_changed_at")
    latest_healthy_at = record.get("latest_healthy_at")
    source_snapshot_at = record.get("source_snapshot_at")

    if latest_healthy_at is not None \
            and latest_healthy_at > observed_at + skew:
        if state_changed_at is not None \
                and state_changed_at > latest_healthy_at + skew:
            return {
                "verdict": CURRENT_FAULT,
                "reasons": [
                    "healthy report after observation, but the target "
                    "changed state again after that; recheck instead of "
                    "dismissing the alert",
                ],
            }
        return {
            "verdict": SUPERSEDED_BY_RECOVERY,
            "reasons": [
                "latest healthy report is after the fault observation",
            ],
        }

    if state_changed_at is not None \
            and state_changed_at > observed_at + skew:
        return {
            "verdict": STALE_ALERT,
            "reasons": [
                "target changed state (recovered / migrated / taken "
                "over) after the fault was observed",
            ],
        }

    if source_snapshot_at is not None \
            and source_snapshot_at <= observed_at + skew \
            and now - source_snapshot_at > snapshot_max_age_seconds:
        return {
            "verdict": STALE_ALERT,
            "reasons": [
                "source snapshot the alert is based on is older than "
                "snapshot_max_age_seconds",
            ],
        }

    return {
        "verdict": CURRENT_FAULT,
        "reasons": [
            "no recovery, state change, or expired snapshot supersedes "
            "the observation; missing evidence is never stale",
        ],
    }


def summarize(results: Any) -> dict:
    """Aggregate ``check_alert`` outputs.

    ``current_fault`` and ``insufficient_evidence`` are blocking, so a
    pipeline cannot treat "we don't know" as a pass. Malformed entries
    count as ``insufficient_evidence``.
    """
    counts = {verdict: 0 for verdict in VERDICTS}
    if not isinstance(results, (list, tuple)):
        counts[INSUFFICIENT_EVIDENCE] = 1
        return {
            "counts": counts,
            "blocking": [{"index": 0, "verdict": INSUFFICIENT_EVIDENCE}],
            "total": 1,
        }
    blocking = []
    for index, item in enumerate(results):
        verdict = item.get("verdict") if isinstance(item, dict) else None
        if not isinstance(verdict, str) or verdict not in counts:
            verdict = INSUFFICIENT_EVIDENCE
        counts[verdict] += 1
        if verdict in (CURRENT_FAULT, INSUFFICIENT_EVIDENCE):
            blocking.append({"index": index, "verdict": verdict})
    return {"counts": counts, "blocking": blocking, "total": len(results)}

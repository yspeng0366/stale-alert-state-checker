# stale-alert-state-checker

Offline pure functions that judge whether an alert or watchdog report
is based on **stale state** — before you page someone for a fault that
already went away, or dismiss one that is still real.

The classic failure: a service is revived, migrated, or taken over
elsewhere, but an old watchdog still reports it unreachable. The
report is not lying about what it saw; it is describing a world that
no longer exists. This checker compares the timestamps you already
have and says which world the alert belongs to.

You supply a structured record (epoch seconds; `None` = unknown):

| Field | Meaning |
|---|---|
| `alert_id` / `target` | Labels only; never used in the verdict |
| `observed_at` | When the fault was observed (required) |
| `state_changed_at` | When the target last recovered / migrated / was taken over |
| `latest_healthy_at` | Latest healthy report for the same fault |
| `source_snapshot_at` | When the source snapshot the alert is based on was taken |
| `now` | Judgement time (required) |

## Verdicts

| Verdict | Meaning |
|---|---|
| `superseded_by_recovery` | A healthy report after the observation covers this fault |
| `stale_alert` | The target changed state after the observation, or the source snapshot the alert is based on has expired (`snapshot_max_age_seconds`, example default 900) |
| `current_fault` | Nothing supersedes the observation — treat it as a live fault |
| `insufficient_evidence` | Malformed record, missing `observed_at`/`now`, or a future timestamp — never treated as stale or safe |

Iron rules:

- **Missing evidence is never stale.** No recovery report and no state
  change on record means `current_fault`, however old the alert feels.
- **Equality is not supersession.** A state change at exactly
  `observed_at`, or within `clock_skew_seconds` (example default 5)
  of it, does not dismiss the alert; cross-system clocks disagree.
- **Recovery, then another change, is not dismissal.** If the target
  changed state again after the healthy report, the verdict is
  `current_fault` — recheck, don't auto-close.
- **Future timestamps are refused**, not interpreted:
  `insufficient_evidence`.
- `summarize()` counts `current_fault` and `insufficient_evidence` as
  **blocking**, so a pipeline cannot quietly treat "we don't know" as
  a pass. A record with unexpected fields is refused outright, without
  echoing the field names back.

## How this differs from neighbours

- A **quota/usage panel staleness detector** compares a displayed
  panel against its source snapshot to find a frozen display. This
  compares an *alert's observation* against *later state changes and
  recovery reports* to decide whether the fault still exists.
- A **dispatch-queue stale watcher** ages queued tasks by heartbeat.
  This never looks at queues or heartbeats; it adjudicates one alert
  against the target's own timeline.
- Alert *cleanup* tools delete old alerts in a vendor system, and
  debounce tools decide whether to fire. This is offline and
  vendor-free: it only returns a verdict for records you hand it.

## What this is not

- **No evidence collection.** It does not probe services, read
  watchdogs, or fetch snapshots. The caller supplies timestamps; if
  the evidence is wrong, the verdict follows the evidence.
- **No alert management.** Nothing here closes, deletes, or sends
  alerts anywhere.
- **No clock authority.** `clock_skew_seconds` is your tolerance for
  cross-system clock disagreement, not a measurement of it.

## Usage

```python
from stale_alert_state import check_alert, summarize

# Example record only -- illustrative placeholders, not a real alert.
record = {
    "alert_id": "example-alert",
    "target": "example-service",
    "observed_at": 1000,
    "state_changed_at": 1500,   # recovered / migrated after observation
    "now": 2000,
}
print(check_alert(record))
# {'verdict': 'stale_alert', 'reasons': [...]}

print(summarize([check_alert(record)]))
# {'counts': {...}, 'blocking': [], 'total': 1}
```

See `config.example.yaml` for the record shape. All values in
examples are illustrative placeholders.

## Tests

```bash
python3 -m unittest discover -s tests
```

40 tests. Zero dependencies; Python 3.9+ standard library only.

## License

MIT

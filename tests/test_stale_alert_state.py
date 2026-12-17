import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from stale_alert_state import check_alert, summarize  # noqa: E402

BASE = {"alert_id": "example-alert", "target": "example-service",
        "observed_at": 1000, "now": 2000}


def rec(**kw):
    r = dict(BASE)
    r.update(kw)
    return r


class CheckAlertTests(unittest.TestCase):
    def verdict(self, record, **kw):
        return check_alert(record, **kw)["verdict"]

    def test_no_superseding_evidence_is_current_fault(self):
        self.assertEqual(self.verdict(rec()), "current_fault")

    def test_state_change_after_observation_is_stale(self):
        self.assertEqual(self.verdict(rec(state_changed_at=1500)),
                         "stale_alert")

    def test_state_change_before_observation_is_current(self):
        self.assertEqual(self.verdict(rec(state_changed_at=500)),
                         "current_fault")

    def test_state_change_equal_is_current(self):
        self.assertEqual(self.verdict(rec(state_changed_at=1000)),
                         "current_fault")

    def test_state_change_within_skew_is_current(self):
        self.assertEqual(self.verdict(rec(state_changed_at=1005)),
                         "current_fault")

    def test_state_change_just_beyond_skew_is_stale(self):
        self.assertEqual(self.verdict(rec(state_changed_at=1006)),
                         "stale_alert")

    def test_zero_skew_makes_one_second_stale(self):
        self.assertEqual(
            self.verdict(rec(state_changed_at=1001), clock_skew_seconds=0),
            "stale_alert")

    def test_healthy_after_observation_supersedes(self):
        self.assertEqual(self.verdict(rec(latest_healthy_at=1500)),
                         "superseded_by_recovery")

    def test_healthy_before_observation_is_current(self):
        self.assertEqual(self.verdict(rec(latest_healthy_at=500)),
                         "current_fault")

    def test_healthy_equal_is_current(self):
        self.assertEqual(self.verdict(rec(latest_healthy_at=1000)),
                         "current_fault")

    def test_healthy_within_skew_is_current(self):
        self.assertEqual(self.verdict(rec(latest_healthy_at=1005)),
            "current_fault")

    def test_recovery_then_later_state_change_is_current(self):
        self.assertEqual(
            self.verdict(rec(latest_healthy_at=1200,
                             state_changed_at=1800)),
            "current_fault")

    def test_recovery_then_state_change_within_skew_supersedes(self):
        self.assertEqual(
            self.verdict(rec(latest_healthy_at=1200,
                             state_changed_at=1205)),
            "superseded_by_recovery")

    def test_expired_snapshot_is_stale(self):
        # now=2000, snapshot=1000, age 1000 > default 900
        self.assertEqual(self.verdict(rec(source_snapshot_at=1000)),
                         "stale_alert")

    def test_snapshot_exactly_max_age_is_current(self):
        self.assertEqual(self.verdict(rec(source_snapshot_at=1100)),
                         "current_fault")

    def test_snapshot_after_observation_is_not_expired_basis(self):
        self.assertEqual(
            self.verdict(rec(observed_at=500, source_snapshot_at=1000)),
            "current_fault")

    def test_custom_snapshot_max_age(self):
        self.assertEqual(
            self.verdict(rec(source_snapshot_at=1000),
                         snapshot_max_age_seconds=2000),
            "current_fault")

    def test_missing_observed_is_insufficient(self):
        self.assertEqual(self.verdict(rec(observed_at=None)),
                         "insufficient_evidence")

    def test_missing_now_is_insufficient(self):
        self.assertEqual(self.verdict(rec(now=None)),
                         "insufficient_evidence")

    def test_empty_record_is_insufficient(self):
        self.assertEqual(self.verdict({}), "insufficient_evidence")

    def test_non_dict_is_insufficient(self):
        for bad in (None, [], "x", 42):
            self.assertEqual(self.verdict(bad), "insufficient_evidence")

    def test_extra_field_is_insufficient_and_not_echoed(self):
        out = check_alert(rec(secret_value="example"))
        self.assertEqual(out["verdict"], "insufficient_evidence")
        self.assertNotIn("secret_value", " ".join(out["reasons"]))

    def test_non_string_key_is_insufficient_not_crash(self):
        r = rec()
        r[1] = "x"
        self.assertEqual(self.verdict(r), "insufficient_evidence")

    def test_bool_timestamp_is_insufficient(self):
        self.assertEqual(self.verdict(rec(observed_at=True)),
                         "insufficient_evidence")

    def test_nan_and_inf_are_insufficient(self):
        for bad in (math.nan, math.inf, -math.inf):
            self.assertEqual(self.verdict(rec(state_changed_at=bad)),
                             "insufficient_evidence")

    def test_string_timestamp_is_insufficient(self):
        self.assertEqual(self.verdict(rec(observed_at="1000")),
                         "insufficient_evidence")

    def test_non_string_alert_id_is_insufficient(self):
        self.assertEqual(self.verdict(rec(alert_id=7)),
                         "insufficient_evidence")

    def test_future_observation_is_insufficient(self):
        self.assertEqual(self.verdict(rec(observed_at=3000)),
                         "insufficient_evidence")

    def test_future_state_change_is_insufficient_not_stale(self):
        self.assertEqual(self.verdict(rec(state_changed_at=3000)),
                         "insufficient_evidence")

    def test_future_within_skew_is_tolerated(self):
        self.assertEqual(self.verdict(rec(observed_at=2005)),
                         "current_fault")

    def test_invalid_params_are_insufficient(self):
        for kw in ({"clock_skew_seconds": -1},
                   {"snapshot_max_age_seconds": -1},
                   {"clock_skew_seconds": True},
                   {"snapshot_max_age_seconds": math.nan}):
            self.assertEqual(self.verdict(rec(), **kw),
                             "insufficient_evidence")

    def test_huge_int_timestamps_do_not_crash(self):
        big = 10 ** 40
        self.assertEqual(
            self.verdict({"observed_at": big, "now": big + 10,
                          "state_changed_at": big + 9}),
            "stale_alert")

    def test_float_timestamps(self):
        self.assertEqual(self.verdict(rec(state_changed_at=1000.5)),
                         "current_fault")

    def test_reasons_present(self):
        out = check_alert(rec(state_changed_at=1500))
        self.assertTrue(out["reasons"])


class SummarizeTests(unittest.TestCase):
    def test_counts_and_blocking(self):
        out = summarize([
            {"verdict": "stale_alert"},
            {"verdict": "current_fault"},
            {"verdict": "superseded_by_recovery"},
            {"verdict": "insufficient_evidence"},
        ])
        self.assertEqual(out["total"], 4)
        self.assertEqual(out["counts"]["stale_alert"], 1)
        self.assertEqual([b["index"] for b in out["blocking"]], [1, 3])

    def test_empty_list(self):
        out = summarize([])
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["blocking"], [])
        self.assertEqual(sum(out["counts"].values()), 0)

    def test_malformed_entries_count_insufficient(self):
        out = summarize([None, {}, {"verdict": "nope"}, "x"])
        self.assertEqual(out["counts"]["insufficient_evidence"], 4)
        self.assertEqual(len(out["blocking"]), 4)

    def test_unhashable_verdict_does_not_crash(self):
        out = summarize([{"verdict": ["current_fault"]}])
        self.assertEqual(out["counts"]["insufficient_evidence"], 1)

    def test_non_list_is_insufficient(self):
        out = summarize("nope")
        self.assertEqual(out["counts"]["insufficient_evidence"], 1)
        self.assertEqual(len(out["blocking"]), 1)

    def test_tuple_accepted(self):
        out = summarize(({"verdict": "stale_alert"},))
        self.assertEqual(out["counts"]["stale_alert"], 1)


if __name__ == "__main__":
    unittest.main()

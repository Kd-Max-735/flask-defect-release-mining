from datetime import datetime, timezone
import unittest

from analysis.rq4.lifecycle import build_lifecycle


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.end = datetime(2024, 1, 3, tzinfo=timezone.utc)

    def issue(self, number=1, created="2024-01-01T00:00:00Z", closed="2024-01-02T00:00:00Z"):
        return {"number": number, "created_at": created, "closed_at": closed, "state": "closed"}

    def link(self, number=1, status="linked", fix_time="2024-01-01T12:00:00+00:00"):
        return {
            "issue_number": number,
            "linkage_status": status,
            "fix_sha": "a" * 40,
            "fix_time": fix_time,
        }

    def release(self, number=1, status="published", release_time="2024-01-02T00:00:00Z"):
        return {
            "issue_number": number,
            "release_status": status,
            "first_release": "1.0",
            "release_time": release_time,
        }

    def test_utc_conversion_and_fractional_same_day_durations(self):
        rows, _ = build_lifecycle(
            [self.issue(created="2024-01-01T00:00:00-05:00", closed="2024-01-01T06:00:00-05:00")],
            [self.link(fix_time="2024-01-01T06:00:00-05:00")],
            [self.release(release_time="2024-01-01T12:00:00-05:00")],
            self.end,
        )
        row = rows[0]
        self.assertEqual(row["event_observed"], 1)
        self.assertAlmostEqual(row["time_to_fix"], 0.25)
        self.assertAlmostEqual(row["time_to_close"], 0.25)
        self.assertAlmostEqual(row["time_to_release"], 0.5)
        self.assertAlmostEqual(row["release_wait"], 0.25)
        self.assertEqual(row["created_at"], "2024-01-01T05:00:00+00:00")

    def test_unreleased_confirmed_fix_is_right_censored(self):
        rows, summary = build_lifecycle(
            [self.issue(closed="")], [self.link()], [self.release("1", "unreleased", "")], self.end
        )
        self.assertEqual(rows[0]["lifecycle_status"], "right_censored_unreleased")
        self.assertEqual(rows[0]["event_observed"], 0)
        self.assertEqual(rows[0]["duration_days"], 2)
        self.assertEqual(summary["right_censored_count"], 1)

    def test_unconfirmed_and_missing_links_are_excluded(self):
        issues = [self.issue(1), self.issue(2)]
        links = [self.link(1, "unlinked"), self.link(2, "missing_data")]
        rows, summary = build_lifecycle(issues, links, [], self.end)
        self.assertEqual([row["event_observed"] for row in rows], [None, None])
        self.assertEqual(summary["excluded_count"], 2)
        self.assertEqual(summary["lifecycle_status_counts"]["excluded_missing_data"], 1)

    def test_negative_fix_interval_is_excluded_without_clamping(self):
        rows, summary = build_lifecycle(
            [self.issue()],
            [self.link(fix_time="2023-12-31T23:59:59Z")],
            [],
            self.end,
        )
        self.assertEqual(rows[0]["lifecycle_status"], "excluded_invalid_data")
        self.assertIsNone(rows[0]["duration_days"])
        self.assertEqual(summary["exclusion_reasons"]["fix_before_created"], 1)

    def test_release_after_observation_end_is_censored(self):
        rows, _ = build_lifecycle(
            [self.issue(closed="")],
            [self.link()],
            [self.release(release_time="2024-01-04T00:00:00Z")],
            self.end,
        )
        self.assertEqual(rows[0]["event_observed"], 0)
        self.assertEqual(rows[0]["duration_days"], 2)
        self.assertEqual(rows[0]["exclusion_reason"], "release_after_observation_end")

    def test_duplicate_issue_keeps_one_excluded_record(self):
        rows, summary = build_lifecycle(
            [self.issue(), self.issue()],
            [self.link()],
            [self.release()],
            self.end,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["lifecycle_status"], "excluded_duplicate")
        self.assertEqual(summary["duplicate_issue_numbers"], 1)
        self.assertEqual(summary["excluded_count"], 1)


if __name__ == "__main__":
    unittest.main()

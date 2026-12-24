import unittest

from analysis.rq4.case_audit import verify_outcome
from analysis.rq4.quality import utc
from analysis.rq4.reporter_groups import summarize


class ReporterTests(unittest.TestCase):
    def setUp(self):
        self.issue = {
            "kind": "issue", "number": "1", "is_bug": "True",
            "is_core_author": "False", "author_association": "NONE",
        }
        self.member = {
            "issue_number": "1", "lifecycle_status": "right_censored_unreleased",
            "event_observed": "0", "duration_days": "10",
        }

    def test_false_unknown_and_empty_core(self):
        unknown = dict(self.issue, number="2", is_core_author="")
        core, other, missing = summarize([self.issue, unknown], [self.member])
        self.assertIsNone(core["coverage_rate"])
        self.assertEqual(other["censored_count"], 1)
        self.assertEqual(missing["defect_count"], 1)

    def test_small_core_group(self):
        issue = dict(self.issue, is_core_author="true", author_association="MEMBER")
        core, _, _ = summarize([issue], [self.member])
        self.assertEqual(core["cohort_count"], 1)

    def test_rejects_bad_identity_and_joins(self):
        for issues, members in (
            ([], [self.member]),
            ([self.issue] * 2, [self.member]),
            ([self.issue], [self.member] * 2),
            ([dict(self.issue, is_core_author="yes")], [self.member]),
            ([dict(self.issue, is_core_author="true")], [self.member]),
        ):
            with self.subTest(issues=issues), self.assertRaises(ValueError):
                summarize(issues, members)


class CaseTests(unittest.TestCase):
    def test_published_censored_and_excluded(self):
        row = {"issue_number": "1", "created_at": "2020-01-01T00:00:00Z"}
        release = utc("2020-01-02T12:00:00Z")
        cutoff = utc("2020-01-04T00:00:00Z")
        verify_outcome(dict(row, lifecycle_status="observed_release", event_observed="1", duration_days="1.5"),
                       release, cutoff)
        verify_outcome(dict(row, lifecycle_status="right_censored_unreleased", event_observed="0", duration_days="3"),
                       None, cutoff)
        verify_outcome(dict(row, lifecycle_status="excluded_missing_data", event_observed="", duration_days=""),
                       None, cutoff)

    def test_rejects_wrong_event_or_elapsed(self):
        row = {
            "issue_number": "1", "created_at": "2020-01-01T00:00:00Z", "duration_days": "1",
            "lifecycle_status": "right_censored_unreleased", "event_observed": "0",
        }
        with self.assertRaises(ValueError):
            verify_outcome(row, None, utc("2020-01-04T00:00:00Z"))

import unittest

from analysis.rq4.evidence_survival import SOURCES, analyze, group_cohort


class EvidenceSurvivalTests(unittest.TestCase):
    def setUp(self):
        self.member = {
            "issue_number": "1", "fix_sha": "a" * 40, "duration_days": "30",
            "event_observed": "1", "lifecycle_status": "observed_release", "linkage_status": "linked",
        }
        self.link = {
            "issue_number": "1", "fix_sha": "a" * 40, "linkage_status": "linked",
            "evidence_type": next(iter(SOURCES)), "confidence": "high",
        }

    def test_rejects_invalid_joins(self):
        for rows, links in (
            ([self.member] * 2, [self.link]),
            ([self.member], []),
            ([self.member], [self.link] * 2),
            ([self.member], [dict(self.link, fix_sha="b" * 40)]),
            ([self.member], [dict(self.link, confidence="low")]),
            ([self.member], [dict(self.link, evidence_type="unknown")]),
        ):
            with self.subTest(rows=len(rows), links=links), self.assertRaises(ValueError):
                group_cohort(rows, links)

    def test_each_issue_counts_once(self):
        groups = group_cohort([self.member], [self.link])
        self.assertEqual(sum(map(len, groups.values())), 1)

    def test_same_day_ties_and_limited_followup(self):
        a, b, c = SOURCES
        rows, test, models = analyze({a: [(90, 1), (90, 0)], b: [(30, 0)], c: [(120, 1)]})
        self.assertEqual(rows[0]["km_median_days"], 90)
        self.assertAlmostEqual(rows[0]["release_probability_90d"], 0.5)
        self.assertIsNone(rows[0]["release_probability_365d"])
        self.assertIsNone(rows[1]["km_median_days"])
        self.assertIsNone(rows[1]["release_probability_90d"])
        self.assertEqual(models[b].predict(30), 1)
        self.assertEqual(test["degrees_of_freedom"], 2)
        self.assertEqual(test["sample_count"], 4)

    def test_exact_half_boundary(self):
        a, b, c = SOURCES
        rows, _, _ = analyze({a: [(day, 1) for day in range(1, 15)], b: [], c: []})
        self.assertEqual(rows[0]["km_median_days"], 7)

    def test_empty_group_and_no_events(self):
        a, b, c = SOURCES
        rows, test, _ = analyze({a: [(120, 0)], b: [], c: []})
        self.assertEqual(rows[0]["release_probability_90d"], 0)
        self.assertIsNone(rows[1]["max_followup_days"])
        self.assertIsNone(test["p_value"])

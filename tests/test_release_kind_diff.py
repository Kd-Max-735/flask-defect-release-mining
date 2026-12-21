"""RQ3 新旧发布类型对账函数的边界测试（D2 R4）。"""

import unittest

from scripts.build_rq3_release_kind_diff import compare_inventory


def _rows():
    return [
        {"tag": "2.0.0", "release_date": "2021-05-11T21:44:16Z", "release_year": "2021", "kind": "major"},
        {"tag": "2.0", "release_date": "2018-04-26T19:25:54Z", "release_year": "2018", "kind": "major"},
        {"tag": "2.1", "release_date": "2022-03-28T19:12:29Z", "release_year": "2022", "kind": "minor"},
        {"tag": "2.1.0", "release_date": "2022-03-28T19:12:30Z", "release_year": "2022", "kind": "minor"},
        {"tag": "2.0.1", "release_date": "2021-05-21T15:52:43Z", "release_year": "2021", "kind": "patch"},
        {"tag": "0.10", "release_date": "2013-06-13T08:35:35Z", "release_year": "2013", "kind": "minor"},
        {"tag": "0.11", "release_date": "2016-05-29T09:02:23Z", "release_year": "2016", "kind": "minor"},
    ]


class ReleaseKindDiffTests(unittest.TestCase):
    def test_every_two_segment_nonzero_minor_is_a_changed_tag(self):
        result = compare_inventory(_rows())

        self.assertEqual(result["total"], 7)
        self.assertEqual(result["changed_count"], 3)
        self.assertEqual(result["unchanged_count"], 4)
        self.assertEqual(
            [item["tag"] for item in result["changed"]], ["0.10", "0.11", "2.1"]
        )
        self.assertTrue(all(item["legacy_kind"] == "patch" for item in result["changed"]))
        self.assertTrue(all(item["kind"] == "minor" for item in result["changed"]))

    def test_transition_matrix_and_old_new_counts(self):
        result = compare_inventory(_rows())

        self.assertEqual(result["legacy_counts"], {"major": 2, "minor": 1, "patch": 4})
        self.assertEqual(result["new_counts"], {"major": 2, "minor": 4, "patch": 1})
        self.assertEqual(
            result["transitions"],
            {
                "major": {"major": 2, "minor": 0, "patch": 0},
                "minor": {"major": 0, "minor": 1, "patch": 0},
                "patch": {"major": 0, "minor": 3, "patch": 1},
            },
        )

    def test_analysis_range_starts_at_2015_utc_inclusive(self):
        result = compare_inventory(_rows())

        self.assertEqual(result["analysis_total"], 6)
        self.assertEqual(result["analysis_changed_count"], 2)
        self.assertEqual(
            [item["tag"] for item in result["analysis_changed"]], ["0.11", "2.1"]
        )
        self.assertEqual(
            result["analysis_legacy_counts"], {"major": 2, "minor": 1, "patch": 3}
        )
        self.assertEqual(
            result["analysis_new_counts"], {"major": 2, "minor": 3, "patch": 1}
        )

    def test_inventory_kind_mismatch_fails_loudly(self):
        rows = _rows()
        rows[2]["kind"] = "patch"
        with self.assertRaisesRegex(ValueError, "不一致"):
            compare_inventory(rows)

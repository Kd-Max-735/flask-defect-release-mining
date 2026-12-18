"""RQ3 正式发布清单构建的边界测试（D2 R3）。"""

import unittest

from scripts.build_rq3_release_inventory import INVENTORY_COLUMNS, build_inventory


def _rows():
    return [
        {"tag": "2.0", "creator_date": "2020-01-02T00:00:00+02:00"},
        {"tag": "2.0.0", "creator_date": "2020-01-01T00:00:00Z"},
        {"tag": "2.0.1", "creator_date": "2020-01-03T00:00:00-05:00"},
        {"tag": "0.10", "creator_date": "2020-12-31T23:30:00-05:00"},
        {"tag": "0.10.0", "creator_date": "2021-01-02T00:00:00Z"},
        {"tag": "0.2", "creator_date": "2021-01-03T00:00:00Z"},
        {"tag": "2.0.0rc1", "creator_date": "2020-01-04T00:00:00Z"},
        {"tag": "1.0.x", "creator_date": "2020-01-04T00:00:00Z"},
        {"tag": "v2.0.0", "creator_date": "2020-01-04T00:00:00Z"},
    ]


class ReleaseInventoryTests(unittest.TestCase):
    def test_only_formal_tags_become_rows_and_each_has_one_kind(self):
        records, summary = build_inventory(_rows())

        self.assertEqual(
            [record["tag"] for record in records],
            ["2.0.0", "2.0", "2.0.1", "0.10", "0.10.0", "0.2"],
        )
        self.assertEqual(summary["raw_tag_count"], 9)
        self.assertEqual(summary["formal_tag_count"], len(records))
        self.assertEqual(summary["excluded_nonformal_count"], 3)
        self.assertEqual(
            summary["excluded_nonformal_tags"], ["1.0.x", "2.0.0rc1", "v2.0.0"]
        )
        self.assertEqual(
            sorted(set(record["kind"] for record in records)),
            ["major", "minor", "patch"],
        )
        self.assertTrue(all(set(record) == set(INVENTORY_COLUMNS) for record in records))

    def test_integer_versions_type_and_utc_normalization(self):
        records, _ = build_inventory(_rows())
        by_tag = {record["tag"]: record for record in records}

        self.assertEqual(
            by_tag["2.0"],
            {
                "tag": "2.0",
                "release_date": "2020-01-01T22:00:00Z",
                "release_year": 2020,
                "version_major": 2,
                "version_minor": 0,
                "version_patch": 0,
                "kind": "major",
            },
        )
        self.assertEqual(by_tag["0.10"]["version_minor"], 10)
        self.assertEqual(by_tag["0.10"]["kind"], "minor")
        self.assertEqual(by_tag["0.10"]["release_date"], "2021-01-01T04:30:00Z")
        self.assertEqual(by_tag["0.10"]["release_year"], 2021)
        self.assertEqual(by_tag["2.0.1"]["version_patch"], 1)
        self.assertEqual(by_tag["2.0.1"]["kind"], "patch")
        self.assertEqual(by_tag["0.2"]["kind"], "minor")
        self.assertEqual(by_tag["0.2"]["version_patch"], 0)

    def test_counts_by_kind_and_year(self):
        _, summary = build_inventory(_rows())

        self.assertEqual(summary["counts_by_kind"], {"major": 2, "minor": 3, "patch": 1})
        self.assertEqual(summary["counts_by_year"], {"2020": 3, "2021": 3})
        self.assertEqual(
            summary["counts_by_kind_year"],
            {
                "major": {"2020": 2},
                "minor": {"2021": 3},
                "patch": {"2020": 1},
            },
        )

    def test_duplicate_tags_are_a_data_error_not_silently_deduplicated(self):
        rows = [
            {"tag": "2.0", "creator_date": "2020-01-01T00:00:00Z"},
            {"tag": "2.0", "creator_date": "2020-01-02T00:00:00Z"},
        ]
        with self.assertRaisesRegex(ValueError, "重复"):
            build_inventory(rows)

    def test_formal_tag_with_missing_or_naive_or_bad_date_is_rejected(self):
        for creator_date in (None, "2020-01-01T00:00:00", "not-a-date", ""):
            with self.subTest(creator_date=creator_date):
                rows = [{"tag": "2.0", "creator_date": creator_date}]
                with self.assertRaises(ValueError) as context:
                    build_inventory(rows)
                self.assertIn("2.0", str(context.exception))

    def test_nonformal_tag_does_not_need_an_anchor(self):
        records, summary = build_inventory([{"tag": "2.0.0rc1", "creator_date": ""}])

        self.assertEqual(records, [])
        self.assertEqual(summary["formal_tag_count"], 0)
        self.assertEqual(summary["excluded_nonformal_tags"], ["2.0.0rc1"])

    def test_missing_tag_value_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "缺少非空字符串 tag"):
            build_inventory([{"tag": "", "creator_date": "2020-01-01T00:00:00Z"}])

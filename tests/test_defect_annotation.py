"""人工标注工具：盲标、完整性及一致性检查。"""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from scripts.defect_annotation import prepare, score


class AnnotationToolTests(unittest.TestCase):
    def test_prepare_is_blinded_and_score_checks_agreement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "issues.jsonl"
            records = [
                {"number": 1, "title": "Request fails", "body": "details", "labels": [], "html_url": "u1"},
                {"number": 2, "title": "Useful feature", "body": "details", "labels": [], "html_url": "u2"},
                {"number": 3, "title": "Crash on start", "body": "trace", "labels": [{"name": "bug"}], "html_url": "u3"},
                {"number": 4, "title": "A PR", "pull_request": {}, "labels": []},
            ]
            source.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
            output = root / "sample"
            prepare(source, output, size=3, seed=7)
            with (output / "annotator_a.csv").open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 3)
            self.assertNotIn("rule_is_bug", rows[0])
            self.assertNotIn("issue_number", rows[0])
            self.assertTrue(all(row["label"] == "" for row in rows))
            with (output / "key.csv").open(encoding="utf-8-sig", newline="") as handle:
                keys = list(csv.DictReader(handle))
            self.assertEqual(sum(int(row["rule_is_bug"]) for row in keys), 2)
            key_map = {row["sample_id"]: row["rule_is_bug"] for row in keys}
            labels_a = [key_map[row["sample_id"]] for row in rows]
            labels_b = list(labels_a)
            labels_b[0] = "1" if labels_b[0] == "0" else "0"
            for name, labels in (("annotator_a.csv", labels_a), ("annotator_b.csv", labels_b)):
                path = output / name
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    table = list(csv.DictReader(handle))
                for row, label in zip(table, labels, strict=True):
                    row["label"] = label
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=list(table[0]), lineterminator="\n")
                    writer.writeheader()
                    writer.writerows(table)
            result = score(output / "annotator_a.csv", output / "annotator_b.csv", output / "key.csv")
            self.assertEqual(result["n"], 3)
            self.assertEqual(result["agreements"], 2)
            self.assertAlmostEqual(result["agreement"], 2 / 3)
            self.assertIn("kappa_ci_low", result)
            self.assertIn("kappa_ci_high", result)
            self.assertEqual(result["kappa_ci_method"], "percentile")
            self.assertEqual(len(result["disagreements"]), 1)
            self.assertIn("rule_vs_a", result)
            self.assertEqual(result["rule_vs_a"]["tp"], 2)


if __name__ == "__main__":
    unittest.main()

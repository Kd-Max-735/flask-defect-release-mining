"""人工标注工具：盲标、完整性及一致性检查。"""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from scripts.defect_annotation import adjudicate, prepare, score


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

    def test_prepare_can_lock_sample_to_frozen_issue_csv_and_rule_column(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "issues.jsonl"
            records = [
                {"number": 1, "title": "Request fails", "body": "details", "labels": [], "html_url": "u1"},
                {"number": 2, "title": "Useful feature", "body": "details", "labels": [], "html_url": "u2"},
                {"number": 3, "title": "Crash on start", "body": "trace", "labels": [], "html_url": "u3"},
            ]
            source.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
            frozen = root / "issues.csv"
            frozen.write_text(
                "number,kind,is_bug\n1,issue,False\n2,issue,True\n3,pr,True\n",
                encoding="utf-8",
            )
            output = root / "sample"
            prepare(source, output, size=2, seed=3, eligible_csv=frozen)
            with (output / "key.csv").open(encoding="utf-8-sig", newline="") as handle:
                keys = {int(row["issue_number"]): int(row["rule_is_bug"]) for row in csv.DictReader(handle)}
            self.assertEqual(set(keys), {1, 2})
            self.assertEqual(keys[1], 0)
            self.assertEqual(keys[2], 1)

    def test_adjudication_preserves_agreements_and_scores_consensus(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fields = ["sample_id", "title", "body", "url", "label", "reason", "notes"]
            a_rows = [
                {"sample_id": "F001", "title": "A", "body": "a", "url": "u1", "label": "0",
                 "reason": "feature", "notes": ""},
                {"sample_id": "F002", "title": "B", "body": "b", "url": "u2", "label": "1",
                 "reason": "crash", "notes": ""},
            ]
            b_rows = [dict(row) for row in a_rows]
            b_rows[1]["label"] = "0"
            b_rows[1]["reason"] = "question"
            paths = {"a": root / "a.csv", "b": root / "b.csv"}
            for key, rows in (("a", a_rows), ("b", b_rows)):
                with paths[key].open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
                    writer.writeheader()
                    writer.writerows(rows)
            key_path = root / "key.csv"
            with key_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["sample_id", "issue_number", "title", "url", "rule_is_bug"],
                    lineterminator="\n",
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {"sample_id": "F001", "issue_number": 1, "title": "A", "url": "u1", "rule_is_bug": 1},
                        {"sample_id": "F002", "issue_number": 2, "title": "B", "url": "u2", "rule_is_bug": 0},
                    ]
                )
            adjudication_path = root / "adjudication.csv"
            summary = adjudicate(paths["a"], paths["b"], key_path, adjudication_path)
            self.assertEqual(summary["disputes"], 1)
            with adjudication_path.open(encoding="utf-8-sig", newline="") as handle:
                table = list(csv.DictReader(handle))
            self.assertNotIn("rule_is_bug", table[0])
            self.assertEqual(table[0]["consensus_label"], "0")
            self.assertEqual(table[1]["consensus_label"], "")
            with self.assertRaises(ValueError):
                score(paths["a"], paths["b"], key_path, adjudication_path)
            table[1]["consensus_label"] = "0"
            table[1]["consensus_reason"] = "maintainer confirms question"
            table[1]["arbitrator"] = "C"
            with adjudication_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(table[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(table)
            result = score(paths["a"], paths["b"], key_path, adjudication_path)
            self.assertEqual(result["adjudication"]["n_disagreements"], 1)
            self.assertIn("rule_vs_consensus", result)
            self.assertEqual(result["missing_reason_a"], [])
            self.assertEqual(result["missing_reason_b"], [])


if __name__ == "__main__":
    unittest.main()

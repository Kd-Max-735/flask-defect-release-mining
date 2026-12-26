import hashlib
import json
import shutil
import subprocess
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.freeze_snapshot import (  # noqa: E402
    build_deliverable_manifest,
    build_snapshot_manifest,
    count_jsonl_rows,
    render_manifest,
    scan_issues,
    to_utc_z,
)


class FreezeSnapshotTest(unittest.TestCase):
    def setUp(self) -> None:
        # 用仓库内被 gitignore 的 tmp/，避免 Windows 沙箱下 TemporaryDirectory
        # 创建的受限 ACL 让子目录不可写；测试结束后尽力清理。
        self.root = ROOT / "tmp" / "test_freeze_snapshot" / uuid.uuid4().hex
        (self.root / "data" / "raw").mkdir(parents=True)
        (self.root / "data" / "processed").mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def _write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def _fixture(self, *, timeline: bool = False, timeline_rows: int = 2, failed: int = 0) -> None:
        records = [
            {"number": 1, "created_at": "2020-01-01T00:00:00Z"},
            {"number": 2, "created_at": "2020-02-01T00:00:00Z"},
            {
                "number": 3,
                "created_at": "2020-03-01T00:00:00Z",
                "pull_request": {"merged_at": None},
            },
        ]
        self._write(
            "data/raw/issues.jsonl",
            "".join(json.dumps(item) + "\n" for item in records),
        )
        self._write(
            "data/raw/git_tags.csv",
            "tag,object_type,creator_date\n"
            "0.1,commit,2020-01-01T00:00:00Z\n"
            "0.2,commit,2020-02-01T00:00:00Z\n",
        )
        self._write(
            "data/raw/git_commits.csv",
            "sha,subject\nabc,first\ndef,second\n",
        )
        self._write(
            "data/raw/git_meta.json",
            json.dumps(
                {
                    "remote": "https://github.com/pallets/flask.git",
                    "head_sha": "abc",
                    "head_describe": "0.2",
                    "tag_count": 2,
                    "commit_count": 2,
                }
            ),
        )
        manifest = {
            "dataset": "flask-defect-release-mining",
            "issues": {
                "file": "issues.jsonl",
                "state": "all",
                "issues": 2,
                "pull_requests": 1,
                "first_created_at": "2020-01-01T00:00:00Z",
                "last_created_at": "2020-03-01T00:00:00Z",
                "collected_at": "2020-04-01T00:00:00+00:00",
            },
            "git": {
                "remote": "https://github.com/pallets/flask.git",
                "head_sha": "abc",
                "head_describe": "0.2",
                "tag_count": 2,
                "commit_count": 2,
            },
        }
        if timeline:
            manifest["timeline"] = {
                "file": "timeline.jsonl",
                "requested": 2,
                "failed": failed,
            }
        self._write("data/raw/MANIFEST.json", json.dumps(manifest))
        if timeline:
            rows = [
                {"issue": 1, "events": []},
                {"issue": 2, "events": []},
            ][:timeline_rows]
            self._write(
                "data/raw/timeline.jsonl",
                "".join(json.dumps(row) + "\n" for row in rows),
            )
        self._write(
            "data/processed/issues.csv",
            "number,kind,created_at\n1,issue,2020-01-01T00:00:00Z\n"
            "2,issue,2020-02-01T00:00:00Z\n"
            "3,pr,2020-03-01T00:00:00Z\n",
        )
        self._write(
            "data/processed/dataset_summary.json",
            json.dumps(
                {
                    "issues": 2,
                    "pull_requests": 1,
                    "bugs_total": 1,
                    "label_coverage": 0.5,
                }
            ),
        )

    def test_builds_public_manifest_with_counts_and_hashes(self) -> None:
        self._fixture()
        manifest = build_snapshot_manifest(self.root)
        self.assertEqual(manifest["manifest_schema"], 2)
        self.assertEqual(manifest["snapshot_id"], "2020-04-01T00:00:00Z")
        self.assertEqual(manifest["coverage"]["C_start"], "2020-01-01T00:00:00Z")
        self.assertEqual(manifest["coverage"]["C_end"], "2020-04-01T00:00:00Z")
        self.assertEqual(manifest["coverage"]["interval"], "[C_start, C_end)")
        self.assertEqual(manifest["coverage"]["derived_from"]["C_end"], "issues.collected_at")
        self.assertEqual(manifest["counts"]["issues"], 2)
        self.assertEqual(manifest["counts"]["pull_requests"], 1)
        self.assertEqual(manifest["counts"]["git_tags"], 2)
        self.assertEqual(manifest["counts"]["git_commits"], 2)
        self.assertEqual(manifest["counts"]["bugs"], 1)
        self.assertFalse(manifest["scope"]["timeline"])
        self.assertIsNone(manifest["counts"]["timeline_issues"])

        files = {entry["path"]: entry for entry in manifest["files"]["raw"]}
        self.assertIn("data/raw/issues.jsonl", files)
        self.assertIn("data/raw/MANIFEST.json", files)
        self.assertFalse(files["data/raw/issues.jsonl"]["tracked"])
        self.assertEqual(
            files["data/raw/issues.jsonl"]["rows"],
            3,
        )
        expected_hash = hashlib.sha256(
            (self.root / "data/raw/issues.jsonl").read_bytes()
        ).hexdigest()
        self.assertEqual(files["data/raw/issues.jsonl"]["sha256"], expected_hash)

        processed = {entry["path"]: entry for entry in manifest["files"]["processed"]}
        self.assertTrue(processed["data/processed/issues.csv"]["tracked"])
        self.assertEqual(processed["data/processed/issues.csv"]["rows"], 3)
        text = render_manifest(manifest)
        self.assertNotIn("token", text.lower())
        self.assertEqual(render_manifest(build_snapshot_manifest(self.root)), text)

    def test_timeline_is_included_only_when_all_issue_rows_exist(self) -> None:
        self._fixture(timeline=True)
        manifest = build_snapshot_manifest(self.root)
        self.assertTrue(manifest["scope"]["timeline"])
        self.assertEqual(manifest["counts"]["timeline_issues"], 2)
        paths = {entry["path"] for entry in manifest["files"]["raw"]}
        self.assertIn("data/raw/timeline.jsonl", paths)

    def test_incomplete_timeline_is_rejected(self) -> None:
        self._fixture(timeline=True, timeline_rows=1)
        with self.assertRaisesRegex(ValueError, "timeline 行数"):
            build_snapshot_manifest(self.root)

    def test_failed_timeline_is_rejected(self) -> None:
        self._fixture(timeline=True, failed=1)
        with self.assertRaisesRegex(ValueError, "失败"):
            build_snapshot_manifest(self.root)

    def test_mismatched_issue_count_is_rejected(self) -> None:
        self._fixture()
        path = self.root / "data/raw/MANIFEST.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["issues"]["issues"] = 99
        path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "issues 行数 不一致"):
            build_snapshot_manifest(self.root)

    def test_coverage_end_uses_collection_time(self) -> None:
        self._fixture()
        path = self.root / "data/raw/MANIFEST.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["issues"]["collected_at"] = "2020-05-01T00:00:00Z"
        path.write_text(json.dumps(payload), encoding="utf-8")
        manifest = build_snapshot_manifest(self.root)
        # C_end 取自采集时间，不要求与最后一条 issue 的创建时间相等。
        self.assertEqual(manifest["coverage"]["C_end"], "2020-05-01T00:00:00Z")

    def test_scan_issues_rejects_duplicate_numbers(self) -> None:
        path = self._write(
            "data/raw/dupes.jsonl",
            '{"number": 1, "created_at": "2020-01-01T00:00:00Z"}\n'
            '{"number": 1, "created_at": "2020-01-02T00:00:00Z"}\n',
        )
        with self.assertRaisesRegex(ValueError, "重复"):
            scan_issues(path)

    def test_helpers(self) -> None:
        self.assertEqual(to_utc_z("2020-01-01T08:00:00+08:00"), "2020-01-01T00:00:00Z")
        path = self._write("data/raw/nums.jsonl", '{"x": 1}\n\n{"x": 2}\n')
        self.assertEqual(count_jsonl_rows(path), 2)

    def test_deliverable_manifest_hashes_only_tracked_style_outputs(self) -> None:
        self._fixture()
        self._write(
            "MANIFEST.json",
            json.dumps({
                "snapshot_id": "2020-04-01T00:00:00Z",
                "coverage": {"C_start": "2020-01-01T00:00:00Z", "C_end": "2020-04-01T00:00:00Z"},
                "counts": {"git_tags": 2, "git_commits": 2},
                "source": {"repository": "pallets/flask"},
            }),
        )
        self._write("figures/example.png", "not-a-real-png")
        self._write(
            "data/processed/issues.csv",
            "number,kind,created_at,label_count,is_bug\n"
            "1,issue,2020-01-01T00:00:00Z,1,true\n"
            "2,issue,2020-02-01T00:00:00Z,0,false\n"
            "3,pr,2020-03-01T00:00:00Z,0,false\n",
        )
        manifest = build_deliverable_manifest(self.root)
        self.assertEqual(manifest["manifest_schema"], 2)
        self.assertNotIn("raw", manifest["files"])
        processed = {entry["path"]: entry for entry in manifest["files"]["processed"]}
        self.assertIn("data/processed/issues.csv", processed)
        self.assertNotIn("data/raw/issues.jsonl", processed)
        self.assertEqual(manifest["counts"]["bugs"], 1)
        self.assertTrue(manifest["provenance"]["raw_snapshot_included"] is False)
        expected_bytes = (self.root / "data/processed/issues.csv").read_bytes().replace(b"\r\n", b"\n")
        expected = hashlib.sha256(expected_bytes).hexdigest()
        self.assertEqual(processed["data/processed/issues.csv"]["sha256"], expected)
        self.assertEqual(render_manifest(manifest), render_manifest(build_deliverable_manifest(self.root)))

    def test_deliverable_manifest_hashes_canonical_lf_independent_of_worktree_eol(self) -> None:
        self._fixture()
        self._write(
            "MANIFEST.json",
            json.dumps({"snapshot_id": "2020-04-01T00:00:00Z", "counts": {}}),
        )
        (self.root / "data/processed/issues.csv").write_bytes(
            b"number,kind,created_at,label_count,is_bug\n"
            b"1,issue,2020-01-01T00:00:00Z,1,true\n"
        )
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(
            [
                "git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                "commit", "-qm", "fixture",
            ],
            cwd=self.root,
            check=True,
        )
        canonical = (self.root / "data/processed/issues.csv").read_bytes()
        # 工作树改成 CRLF 不应改变清单：它冻结的是规范 LF 字节。
        (self.root / "data/processed/issues.csv").write_bytes(canonical.replace(b"\n", b"\r\n"))
        manifest = build_deliverable_manifest(self.root)
        entry = next(
            item for item in manifest["files"]["processed"]
            if item["path"] == "data/processed/issues.csv"
        )
        self.assertEqual(entry["sha256"], hashlib.sha256(canonical).hexdigest())
        self.assertEqual(entry["bytes"], len(canonical))


if __name__ == "__main__":
    unittest.main()

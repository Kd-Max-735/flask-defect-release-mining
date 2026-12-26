"""RQ4 数据采集及质量检查的回归测试。"""

import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from analysis.rq4.collect import CollectionClient, collect_timeline, fetch_timeline
from analysis.rq4.quality import read_issues, summarize, utc


class QualityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)

    def json_file(self, name, value):
        (self.work / name).write_text(json.dumps(value), encoding="utf-8")

    def jsonl_file(self, name, rows):
        (self.work / name).write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )

    def csv_file(self, name, fields, rows):
        with (self.work / name).open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def test_statistics_deduplicate_and_separate_prs(self):
        stamp = "2026-01-01T08:00:00+08:00"
        sha = "a" * 40
        issue = {"number": 1, "state": "closed", "labels": [], "created_at": stamp}
        pr = {"number": 2, "pull_request": {}, "state": "open", "labels": [], "created_at": "bad"}
        self.jsonl_file("issues.jsonl", [issue, issue, pr])
        self.json_file("issues_snapshot.json", {"completed_at": stamp})
        self.json_file("git_meta.json", {
            "shallow": False, "fsck_passed": True, "head_sha": sha,
            "commit_count": 1, "tag_count": 6,
        })
        commit = {
            "sha": sha, "committed_at": stamp, "authored_at": stamp,
            "parents": "", "subject": "subject", "message": "subject\n",
        }
        self.csv_file("git_commits.csv", list(commit), [commit, commit])
        tag = {"target_sha": sha, "kind": "lightweight", "creator_date": stamp, "tagger_date": ""}
        self.csv_file(
            "git_tags.csv", ["tag", *tag],
            [{"tag": name, **tag} for name in ("0.1", "1.2.3", "1.3rc1", "1.3a1", "1.3b1", "2.0-dev")],
        )
        self.jsonl_file("timeline.jsonl", [
            {"issue": 1, "events": [], "collected_at": stamp},
            {"issue": 2, "events": [], "collected_at": stamp},
        ])

        manifest, quality = summarize(self.work)
        self.assertEqual(quality["issues_prs"]["raw_issues"], 2)
        self.assertEqual(quality["issues_prs"]["issues"], 1)
        self.assertEqual(quality["issues_prs"]["prs"], 1)
        self.assertEqual(quality["issues_prs"]["duplicate_numbers"], 1)
        self.assertEqual(quality["issues_prs"]["created_at"]["invalid"], 1)
        self.assertEqual(quality["issues_prs"]["closed_at"]["missing_required"], 1)
        self.assertEqual(quality["issues_prs"]["created_at"]["earliest"], "2026-01-01T00:00:00+00:00")
        self.assertEqual(quality["commits"]["duplicate_shas"], 1)
        self.assertEqual(quality["tags"]["formal_releases"], 2)
        self.assertEqual(quality["tags"]["tagger_date"]["missing_required"], 0)
        self.assertEqual(quality["timeline"]["covered"], 1)
        self.assertEqual(quality["timeline"]["outside_issue_targets"], 1)
        self.assertTrue(quality["git_history"]["complete"])
        self.assertTrue(manifest["timeline"]["complete"])
        self.json_file("issues_snapshot.json", {"started_at": stamp})
        self.assertFalse(summarize(self.work)[1]["timeline"]["complete"])

    def test_bad_json_missing_key_and_missing_file(self):
        path = self.work / "issues.jsonl"
        with self.assertRaises(FileNotFoundError):
            read_issues(path)
        path.write_text('{"number": 1}\nbroken', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"issues.jsonl:2"):
            read_issues(path)
        self.jsonl_file(path.name, [{"state": "open"}])
        with self.assertRaisesRegex(ValueError, r"issues.jsonl:1.*number"):
            read_issues(path)

    def test_utc_requires_timezone(self):
        self.assertEqual(utc("2026-01-01T00:00:00Z").isoformat(), "2026-01-01T00:00:00+00:00")
        self.assertIsNone(utc("2026-01-01T00:00:00"))
        self.assertIsNone(utc("2026-02-30T00:00:00Z"))
        self.assertIsNone(utc(None))


class CollectorTests(unittest.TestCase):
    def test_follows_cursor_and_reuses_saved_pages(self):
        import requests

        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            endpoint = "/repos/pallets/flask/issues"
            responses = []
            for n in (1, 2):
                response = requests.Response()
                response.status_code = 200
                response._content = json.dumps([{"number": n}]).encode("utf-8")
                responses.append(response)
            responses[0].headers["Link"] = (
                '<https://api.github.com/repositories/123/issues?per_page=100&after=cursor>; rel="next"'
            )
            client = CollectionClient(cache)
            client.interval = 0
            self.addCleanup(client.session.close)
            network = Mock(side_effect=responses)
            def send(request, **kwargs):
                response = network(request)
                client.capture_next_page(response)
                return response

            client.session.send = send
            expected = [{"number": 1}, {"number": 2}]
            self.assertEqual(list(client.paginate(endpoint)), expected)
            self.assertIn("after=cursor", network.call_args.args[0].url)
            self.assertEqual(network.call_count, 2)
            self.assertEqual(list(client.paginate(endpoint)), expected)
            self.assertEqual(network.call_count, 2)

    def test_timeline_keeps_close_and_cross_reference_and_deduplicates(self):
        event = {"event": "closed", "id": 123, "commit_id": "a" * 40}
        cross = {"event": "cross-referenced", "node_id": "x", "source": {
            "issue": {"number": 2, "pull_request": {"url": "example"}, "html_url": "example/pull/2"},
        }}
        client = Mock()
        client.paginate.return_value = [event, event, {"event": "commented"}, cross]
        timeline = fetch_timeline(client, 1)
        self.assertEqual(timeline["issue"], 1)
        self.assertEqual([row["event"] for row in timeline["events"]], ["closed", "cross-referenced"])
        self.assertEqual(timeline["events"][0]["commit_id"], "a" * 40)
        self.assertTrue(timeline["events"][1]["source_is_pr"])
        self.assertEqual(timeline["events"][1]["source_number"], 2)

    def test_timeline_progress_uses_issue_count(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "issues_snapshot.json").write_text(
                '{"completed_at": "2026-01-01T00:00:00Z"}', encoding="utf-8"
            )
            (root / "issues.jsonl").write_text(
                '{"number": 1}\n{"number": 2, "pull_request": {}}\n', encoding="utf-8"
            )
            output = io.StringIO()
            with redirect_stdout(output), patch("analysis.rq4.collect.CollectionClient") as client:
                client.return_value.paginate.return_value = []
                collect_timeline(root, limit=0)
                collect_timeline(root, limit=0)
            self.assertEqual(output.getvalue().splitlines(), ["Timeline 已有 1/1 条"] * 2)
            client.return_value.paginate.assert_called_once()


if __name__ == "__main__":
    unittest.main()

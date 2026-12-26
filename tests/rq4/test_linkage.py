"""RQ4 Issue 到修复提交关联边界测试。"""

import subprocess
import tempfile
import unittest
from pathlib import Path

from analysis.rq4.linkage import collect_candidates, select_links


class LinkageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.git_dir = Path(directory.name)
        subprocess.run(["git", "init", "-q"], cwd=self.git_dir, check=True)
        self.shas = []
        for index in range(1, 5):
            (self.git_dir / f"{index}.txt").write_text(str(index), encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=self.git_dir, check=True)
            subprocess.run(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", f"commit {index}"],
                cwd=self.git_dir,
                check=True,
            )
            self.shas.append(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.git_dir, text=True).strip())
        self.issues = {number: {"number": number} for number in range(1, 10)}
        self.commits = [
            {"sha": sha, "committed_at": f"2020-01-0{index}T00:00:00Z", "subject": f"commit {index}"}
            for index, sha in enumerate(self.shas, 1)
        ]

    def candidates(self, timelines=None, pull_requests=None, commits=None):
        return collect_candidates(
            self.issues,
            timelines or {},
            commits or self.commits,
            pull_requests or {},
            git_dir=self.git_dir,
        )

    def test_explicit_close_commit_is_high_confidence(self):
        rows = self.candidates({1: [{"event": "closed", "commit_id": self.shas[0]}]})
        self.assertEqual(rows[0]["evidence_type"], "timeline_closed_commit")
        self.assertEqual(rows[0]["confidence"], "high")
        self.assertEqual(rows[0]["fix_sha"], self.shas[0])

    def test_merged_same_repo_pr_must_explicitly_close_issue(self):
        timelines = {2: [{"event": "cross-referenced", "source_is_pr": True, "source_number": 20}]}
        prs = {20: {
            "state": "closed", "merged_at": "2020-01-01T00:00:00Z", "base_repo": "pallets/flask",
            "merge_commit_sha": self.shas[1], "closes_issue_numbers": [2],
        }}
        row = self.candidates(timelines, prs)[0]
        self.assertEqual(row["evidence_type"], "merged_pr_closes_issue")
        self.assertEqual(row["confidence"], "high")

    def test_unmerged_pr_is_retained_but_not_high_confidence(self):
        timeline = {3: [{"event": "cross-referenced", "source_is_pr": True, "source_number": 21}]}
        prs = {21: {"state": "open", "base_repo": "pallets/flask", "merge_commit_sha": self.shas[0]}}
        rows = self.candidates(timeline, prs)
        self.assertEqual(rows[0]["evidence_type"], "unmerged_pr_reference")
        self.assertEqual(rows[0]["confidence"], "low")

    def test_merged_cross_reference_without_close_statement_is_low_confidence(self):
        timeline = {4: [{"event": "cross-referenced", "source_is_pr": True, "source_number": 22}]}
        prs = {22: {
            "state": "closed", "merged_at": "2020-01-01T00:00:00Z", "base_repo": "pallets/flask",
            "merge_commit_sha": self.shas[0], "closes_issue_numbers": [],
        }}
        self.assertEqual(self.candidates(timeline, prs)[0]["confidence"], "low")

    def test_ordinary_commit_reference_is_not_high_confidence(self):
        commits = [{**self.commits[0], "subject": "Improve handling for #5"}]
        rows = self.candidates(commits=commits)
        self.assertEqual(rows[0]["evidence_type"], "ordinary_reference")
        self.assertEqual(rows[0]["confidence"], "low")

    def test_explicit_commit_closing_syntax_is_high_confidence(self):
        commits = [{**self.commits[0], "subject": "Fixes #5"}]
        rows = self.candidates(commits=commits)
        self.assertEqual(rows[0]["evidence_type"], "commit_message_closes_issue")
        self.assertEqual(rows[0]["confidence"], "high")

    def test_closing_syntax_in_commit_body_is_high_confidence(self):
        commits = [{
            **self.commits[0],
            "subject": "Preserve the request context",
            "message": "Preserve the request context\n\nCloses #5.",
        }]
        rows = self.candidates(commits=commits)
        self.assertEqual(rows[0]["evidence_type"], "commit_message_closes_issue")
        self.assertEqual(rows[0]["confidence"], "high")
        self.assertIn("提交信息", rows[0]["reason"])

    def test_multiple_high_confidence_shas_remain_ambiguous(self):
        timelines = {6: [
            {"event": "closed", "commit_id": self.shas[0]},
            {"event": "closed", "commit_id": self.shas[1]},
        ]}
        links = select_links(self.issues, self.candidates(timelines), sample_scope="exploratory_all_issues")
        self.assertEqual(links[5]["linkage_status"], "ambiguous")
        self.assertEqual(links[5]["fix_sha"], "")

    def test_nonexistent_sha_is_retained_as_unverified(self):
        rows = self.candidates({7: [{"event": "closed", "commit_id": "f" * 40}]})
        self.assertEqual(rows[0]["candidate_status"], "sha_absent_from_upstream_history")
        self.assertEqual(rows[0]["confidence"], "none")
        self.assertIn("不在 Flask 上游", rows[0]["reason"])

    def test_missing_sha_has_missing_reason(self):
        rows = self.candidates({7: [{"event": "closed"}]})
        self.assertEqual(rows[0]["candidate_status"], "invalid_or_missing_sha")
        self.assertIn("未提供修复 SHA", rows[0]["reason"])

    def test_malformed_sha_has_format_reason(self):
        rows = self.candidates({7: [{"event": "closed", "commit_id": "not-a-sha"}]})
        self.assertEqual(rows[0]["candidate_status"], "invalid_sha_format")
        self.assertIn("格式无效", rows[0]["reason"])

    def test_duplicate_close_events_are_deduplicated(self):
        event = {"event": "closed", "commit_id": self.shas[2]}
        rows = self.candidates({8: [event, event]})
        self.assertEqual(len(rows), 1)

    def test_external_pr_is_retained_as_unverified(self):
        timeline = {9: [{"event": "cross-referenced", "source_is_pr": True, "source_number": 23}]}
        prs = {23: {
            "state": "closed", "merged_at": "2020-01-01T00:00:00Z", "base_repo": "other/flask",
            "merge_commit_sha": self.shas[3], "closes_issue_numbers": [9],
        }}
        row = self.candidates(timeline, prs)[0]
        self.assertEqual(row["candidate_status"], "pr_targets_external_repository")
        self.assertEqual(row["confidence"], "low")

    def test_external_close_commit_url_is_not_counted_as_flask_fix(self):
        timeline = {9: [{
            "event": "closed", "commit_id": self.shas[0],
            "commit_url": "https://api.github.com/repos/pallets/werkzeug/commits/" + self.shas[0],
        }]}
        row = self.candidates(timeline)[0]
        self.assertEqual(row["evidence_type"], "external_commit_reference")
        self.assertEqual(row["confidence"], "low")

    def test_unrelated_issue_remains_explicitly_unlinked(self):
        links = select_links(self.issues, [], sample_scope="exploratory_all_issues")
        self.assertEqual(links[0]["linkage_status"], "unlinked")
        self.assertIn("没有找到", links[0]["reason"])

    def test_reopened_issue_does_not_keep_old_close_as_final_link(self):
        timeline = {1: [
            {"event": "closed", "commit_id": self.shas[0], "created_at": "2020-01-01T00:00:00Z"},
            {"event": "reopened", "created_at": "2020-01-02T00:00:00Z"},
        ]}
        issue = {1: {"number": 1, "state": "open"}}
        candidates = self.candidates(timeline)
        links = select_links(issue, candidates, sample_scope="exploratory_all_issues", timelines=timeline)
        self.assertEqual(links[0]["linkage_status"], "reopened")
        self.assertEqual(links[0]["fix_sha"], "")

    def test_missing_pr_details_are_reported_as_missing_data(self):
        timeline = {2: [{"event": "cross-referenced", "source_is_pr": True, "source_number": 25}]}
        candidates = self.candidates(timeline)
        issue = {2: {"number": 2, "state": "closed"}}
        links = select_links(issue, candidates, sample_scope="exploratory_all_issues", timelines=timeline)
        self.assertEqual(candidates[0]["candidate_status"], "pr_details_missing")
        self.assertEqual(links[0]["linkage_status"], "missing_data")
        self.assertIn("没有该 PR 详情", links[0]["reason"])

    def test_missing_reason_does_not_depend_on_candidate_order(self):
        issue = {7: {"number": 7, "state": "closed"}}
        timelines = {7: [{"event": "closed"}, {"event": "closed", "commit_id": "not-a-sha"}]}
        candidates = self.candidates(timelines)
        first = select_links(issue, candidates, sample_scope="exploratory_all_issues")[0]
        second = select_links(issue, list(reversed(candidates)), sample_scope="exploratory_all_issues")[0]
        self.assertEqual(first["linkage_status"], "missing_data")
        self.assertEqual(first["reason"], second["reason"])
        self.assertIn("未提供修复 SHA", first["reason"])


if __name__ == "__main__":
    unittest.main()

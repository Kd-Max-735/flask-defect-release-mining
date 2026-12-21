"""RQ4 修复提交到正式发布映射测试。"""

import subprocess
import tempfile
import unittest
from pathlib import Path

from analysis.rq4.release import map_releases


class ReleaseMappingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name) / "upstream"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.git("commit", "--allow-empty", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args):
        result = subprocess.run(
            ["git", *args], cwd=self.repo, capture_output=True, text=True, check=True,
        )
        return result.stdout.strip()

    def commit(self, subject):
        self.git("commit", "--allow-empty", "-qm", subject)
        return self.git("rev-parse", "HEAD")

    @staticmethod
    def tag(name, target, date, kind="lightweight", tagger_date=""):
        return {
            "tag": name,
            "target_sha": target,
            "kind": kind,
            "creator_date": date,
            "tagger_date": tagger_date,
        }

    @staticmethod
    def link(sha, fix_time="2020-01-01T00:00:00+00:00", **values):
        return {
            "issue_number": 1, "fix_sha": sha, "fix_time": fix_time,
            "linkage_status": "linked", **values,
        }

    def test_earliest_release_uses_time_and_excludes_prerelease(self):
        fix = self.commit("fix")
        tags = [
            self.tag("2.0", fix, "2020-04-01T00:00:00+00:00"),
            self.tag("1.9.9", fix, "2020-02-01T00:00:00+00:00"),
            self.tag("1.9rc1", fix, "2020-01-15T00:00:00+00:00"),
        ]
        mappings, _ = map_releases([self.link(fix)], tags, self.repo)
        self.assertEqual(mappings[0]["first_release"], "1.9.9")
        self.assertEqual(mappings[0]["release_status"], "published")
        self.assertEqual(mappings[0]["tag_time_source"], "creator_date_commit_time_proxy")

    def test_unreleased_commit_and_bad_sha_remain_unmapped(self):
        fix = self.commit("fix")
        missing = "f" * 40
        links = [self.link(fix), self.link(missing, issue_number=2)]
        tags = [self.tag("1.0", self.base, "2020-02-01T00:00:00+00:00")]
        mappings, _ = map_releases(links, tags, self.repo)
        self.assertEqual(mappings[0]["release_status"], "unreleased")
        self.assertEqual(mappings[1]["release_status"], "fix_sha_not_in_history")

    def test_different_branches_and_annotated_tag_time(self):
        fix = self.commit("fix")
        main_target = self.commit("main followup")
        self.git("checkout", "-q", fix)
        self.git("checkout", "-qb", "maintenance")
        maintenance_target = self.commit("maintenance followup")
        tags = [
            self.tag("3.0", main_target, "2020-04-01T00:00:00+00:00"),
            self.tag(
                "2.9.4", maintenance_target, "2020-03-01T00:00:00+00:00",
                kind="annotated", tagger_date="2020-03-01T00:00:00+00:00",
            ),
        ]
        mappings, _ = map_releases([self.link(fix)], tags, self.repo)
        self.assertEqual(mappings[0]["first_release"], "2.9.4")
        self.assertEqual(mappings[0]["tag_time_source"], "tagger_date")
        self.assertEqual(mappings[0]["candidate_count"], 2)

    def test_tag_time_before_fix_is_flagged(self):
        fix = self.commit("fix")
        tags = [self.tag("1.0", fix, "2019-12-31T00:00:00+00:00")]
        mappings, candidates = map_releases([self.link(fix)], tags, self.repo)
        self.assertEqual(mappings[0]["release_status"], "tag_before_fix")
        self.assertEqual(candidates[0]["status"], "tag_before_fix")

    def test_invalid_tag_target_is_not_counted_as_a_release(self):
        fix = self.commit("fix")
        tags = [self.tag("1.0", "0" * 40, "2020-02-01T00:00:00+00:00")]
        mappings, candidates = map_releases([self.link(fix)], tags, self.repo)
        self.assertEqual(mappings[0]["release_status"], "invalid_tag_data")
        self.assertEqual(candidates[0]["status"], "invalid_tag")

    def test_ambiguous_fix_candidates_are_not_asserted_as_released(self):
        fix = self.commit("fix")
        link = self.link(fix, linkage_status="ambiguous")
        tags = [self.tag("1.0", fix, "2020-02-01T00:00:00+00:00")]
        mappings, _ = map_releases([link], tags, self.repo)
        self.assertEqual(mappings[0]["release_status"], "ambiguous_fix_commit")
        self.assertEqual(mappings[0]["first_release"], "")


if __name__ == "__main__":
    unittest.main()

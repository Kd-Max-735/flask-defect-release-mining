"""共享缺陷关键词规则的回归测试。"""

import unittest

from scripts.build_dataset import has_bug_keyword


class BugKeywordTests(unittest.TestCase):
    def test_debug_words_do_not_trigger_bug_keyword(self):
        for title in (
            "Consider debug=True in test client.",
            "Gunicorn and debugging",
            "Allow debugger to be controlled from application configuration",
            "Improve alt text for Debug Mode interactive debugger image",
            "Flask Bugtracker is not obvious",
            "Review Flask-Exceptional for approval.",
            "A terror happened during setup",
        ):
            with self.subTest(title=title):
                self.assertFalse(has_bug_keyword(title))

    def test_defect_terms_and_inflections_still_match(self):
        for title in (
            "Bug in url_for()",
            "Two bugs in the example",
            "Bugfix for request parsing",
            "Bugfixes for request parsing",
            "Request parsing fails",
            "Request parsing failure",
            "Request parsing crashed",
            "Request parsing raises exceptions",
            "AttributeError when parsing the request",
            "HTTPException is raised by the routing layer",
            "TRAP_BAD_REQUEST_ERRORS is enabled by default",
            "handle_exception does not catch everything",
            "Regression in session handling",
            "Relative import doesn't work",
            "Flask 启动时错误",
        ):
            with self.subTest(title=title):
                self.assertTrue(has_bug_keyword(title))

    def test_substrings_inside_unrelated_words_do_not_match(self):
        for title in ("Terraform configuration", "Wrongdoing policy", "Tracebackable logger"):
            with self.subTest(title=title):
                self.assertFalse(has_bug_keyword(title))


if __name__ == "__main__":
    unittest.main()

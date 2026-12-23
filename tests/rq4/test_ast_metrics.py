import unittest

from analysis.rq4.ast_metrics import compare_sources


class AstMetricsTests(unittest.TestCase):
    def test_detects_added_deleted_and_modified_functions(self):
        before = "def removed():\n    return 1\n\ndef changed():\n    return 1\n"
        after = "def added():\n    return 1\n\ndef changed():\n    return 2\n"
        result = compare_sources(before, after)
        self.assertEqual(result["functions_added"], 1)
        self.assertEqual(result["functions_deleted"], 1)
        self.assertEqual(result["functions_modified"], 1)

    def test_counts_async_functions_and_changed_methods(self):
        before = "class View:\n    async def get(self):\n        return 1\n"
        after = "class View:\n    async def get(self):\n        return 2\n"
        result = compare_sources(before, after)
        self.assertEqual(result["async_functions_affected"], 1)
        self.assertEqual(result["classes_affected"], 1)

    def test_records_syntax_errors(self):
        result = compare_sources("def broken(:\n", "def ok():\n    return True\n")
        self.assertEqual(result["parse_failures"], 1)
        self.assertEqual(result["functions_added"], 0)

    def test_new_and_deleted_files_count_functions(self):
        added = compare_sources(None, "def created():\n    pass\n")
        deleted = compare_sources("def removed():\n    pass\n", None)
        self.assertEqual(added["functions_added"], 1)
        self.assertEqual(deleted["functions_deleted"], 1)


if __name__ == "__main__":
    unittest.main()

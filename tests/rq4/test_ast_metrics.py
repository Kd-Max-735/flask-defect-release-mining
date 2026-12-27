import unittest

from analysis.rq4.ast_metrics import compare_sources, is_test_path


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

    def test_definitions_inside_control_flow_are_measured(self):
        before = "if TYPE_CHECKING:\n    class Handler:\n        def __call__(self):\n            pass\n"
        after = "if TYPE_CHECKING:\n    pass\n"
        result = compare_sources(before, after)
        self.assertEqual(result["functions_deleted"], 1)
        self.assertEqual(result["classes_affected"], 1)

    def test_moving_function_into_conditional_is_not_a_deletion(self):
        before = "def helper():\n    return 1\n"
        after = "if True:\n    def helper():\n        return 1\n"
        result = compare_sources(before, after)
        self.assertEqual(result["functions_added"], 0)
        self.assertEqual(result["functions_deleted"], 0)
        self.assertEqual(result["functions_modified"], 0)

    def test_nested_helper_change_is_not_double_counted_on_parent(self):
        before = "def outer():\n    def helper():\n        return 1\n    return helper()\n"
        after = "def outer():\n    def helper():\n        return 2\n    return helper()\n"
        result = compare_sources(before, after)
        self.assertEqual(result["functions_added"], 0)
        self.assertEqual(result["functions_modified"], 1)

    def test_adding_nested_helper_does_not_mark_parent_modified(self):
        before = "def outer():\n    return compute()\n"
        after = "def outer():\n    def helper():\n        return 1\n    return compute()\n"
        result = compare_sources(before, after)
        self.assertEqual(result["functions_added"], 1)
        self.assertEqual(result["functions_modified"], 0)

    def test_helper_added_in_existing_conditional_does_not_modify_parent(self):
        before = "def outer():\n    if flag:\n        pass\n    return compute()\n"
        after = (
            "def outer():\n    if flag:\n        def helper():\n            return 1\n"
            "    return compute()\n"
        )
        result = compare_sources(before, after)
        self.assertEqual(result["functions_added"], 1)
        self.assertEqual(result["functions_modified"], 0)

    def test_helper_added_in_existing_match_case_does_not_modify_parent(self):
        before = (
            "def outer(value):\n    match value:\n        case 1:\n            pass\n"
            "    return compute()\n"
        )
        after = (
            "def outer(value):\n    match value:\n        case 1:\n"
            "            def helper():\n                return 1\n"
            "    return compute()\n"
        )
        result = compare_sources(before, after)
        self.assertEqual(result["functions_added"], 1)
        self.assertEqual(result["functions_modified"], 0)

    def test_async_inside_conditional_and_test_paths_are_covered(self):
        before = "if True:\n    pass\n"
        after = "if True:\n    async def fetch():\n        return 1\n"
        result = compare_sources(before, after)
        self.assertEqual(result["functions_added"], 1)
        self.assertEqual(result["async_functions_affected"], 1)
        self.assertTrue(is_test_path("flask/testsuite/basic.py"))
        self.assertTrue(is_test_path("tests/test_app.py"))
        self.assertFalse(is_test_path("src/flask/app.py"))


if __name__ == "__main__":
    unittest.main()

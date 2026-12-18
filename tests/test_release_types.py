"""RQ3 正式发布标签过滤与版本解析的边界测试（协议 v1.1 §3.2）。"""

import unittest

from analysis.release_types import is_release_tag, parse_release_tag


class ReleaseTagFilteringTests(unittest.TestCase):
    def test_formal_two_and_three_segment_tags_are_accepted(self):
        tags = (
            "2.0",
            "2.0.0",
            "0.10",
            "2.1.0",
            "2.0.1",
            "1.0.0",
            "0.0.0",
            "10.20.30",
        )
        for tag in tags:
            with self.subTest(tag=tag):
                self.assertTrue(is_release_tag(tag))

    def test_prerelease_dev_build_and_alpha_tags_are_rejected(self):
        tags = ("1.0rc1", "2.0.0b1", "2.0.0-dev", "0.10-dev", "2.0.0-alpha")
        for tag in tags:
            with self.subTest(tag=tag):
                self.assertFalse(is_release_tag(tag))

    def test_wrong_shape_prefix_whitespace_or_empty_tags_are_rejected(self):
        tags = ("v2.0.0", "2", "2.0.0.1", "2..0", "", " 2.0", "2.0 ", "2.0\n")
        for tag in tags:
            with self.subTest(tag=tag):
                self.assertFalse(is_release_tag(tag))

    def test_non_string_inputs_are_not_release_tags(self):
        for value in (None, 2.0, b"2.0", ["2.0"], ("2.0",)):
            with self.subTest(value=value):
                self.assertFalse(is_release_tag(value))


class ReleaseTagParsingTests(unittest.TestCase):
    def test_two_segment_tags_are_padded_to_integer_triples(self):
        self.assertEqual(parse_release_tag("2.0"), (2, 0, 0))
        self.assertEqual(parse_release_tag("0.10"), (0, 10, 0))
        self.assertEqual(parse_release_tag("2.1"), (2, 1, 0))

    def test_three_segment_tags_are_parsed_as_integer_triples(self):
        self.assertEqual(parse_release_tag("2.0.0"), (2, 0, 0))
        self.assertEqual(parse_release_tag("2.1.0"), (2, 1, 0))
        self.assertEqual(parse_release_tag("2.0.1"), (2, 0, 1))
        self.assertEqual(parse_release_tag("10.2.3"), (10, 2, 3))

    def test_numeric_conversion_is_decimal_not_lexicographic(self):
        self.assertEqual(parse_release_tag("0.10"), (0, 10, 0))
        self.assertEqual(parse_release_tag("0.2"), (0, 2, 0))
        self.assertNotEqual(parse_release_tag("0.10"), (0, 1, 0))

    def test_invalid_or_prerelease_tags_raise_readable_error(self):
        tags = ("1.0rc1", "2.0.0b1", "2.0.0-dev", "v2.0.0", "2", "2.0.0.1", "2..0", "")
        for tag in tags:
            with self.subTest(tag=tag):
                with self.assertRaises(ValueError) as context:
                    parse_release_tag(tag)
                self.assertIn(repr(tag), str(context.exception))

    def test_non_string_input_raises_value_error(self):
        for value in (None, 2.0, b"2.0"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_release_tag(value)

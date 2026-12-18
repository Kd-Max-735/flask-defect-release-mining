"""RQ3 正式发布标签过滤与版本解析的边界测试（协议 v1.1 §3.2）。"""

import unittest

from analysis.release_types import (
    RELEASE_TYPES,
    classify_release,
    is_release_tag,
    legacy_release_kind,
    parse_release_tag,
    release_types,
)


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


class ReleaseTypeClassificationTests(unittest.TestCase):
    def test_two_and_three_segment_major_tags(self):
        for tag in ("2.0", "2.0.0", "1.0.0", "0.0.0", "10.0"):
            with self.subTest(tag=tag):
                self.assertEqual(classify_release(tag), "major")

    def test_two_and_three_segment_minor_tags(self):
        for tag in ("0.10", "2.1", "2.1.0", "0.10.0", "0.9"):
            with self.subTest(tag=tag):
                self.assertEqual(classify_release(tag), "minor")

    def test_patch_tags_require_nonzero_patch_component(self):
        for tag in ("2.0.1", "0.0.1", "2.1.3", "0.0.2"):
            with self.subTest(tag=tag):
                self.assertEqual(classify_release(tag), "patch")

    def test_major_check_requires_both_minor_and_patch_zero(self):
        for tag in ("2.1.0", "2.0.1", "2.1.1"):
            with self.subTest(tag=tag):
                self.assertNotEqual(classify_release(tag), "major")

    def test_classification_uses_version_syntax_not_call_order_or_date(self):
        # 子版本号按十进制整数理解；"0.10" 是 minor，不应被当字符串或日期排序。
        self.assertEqual(classify_release("0.10"), "minor")
        self.assertEqual(classify_release("0.9"), "minor")
        self.assertEqual(classify_release("10.0.0"), "major")
        # 同一标签先判定/后判定都返回同一结果，函数不持有发布日期或顺序状态。
        self.assertEqual(classify_release("2.0"), classify_release("2.0"))
        self.assertEqual(classify_release("0.10"), classify_release("0.10"))
        self.assertEqual(classify_release("2.0.1"), classify_release("2.0.1"))

    def test_invalid_or_prerelease_input_raises_instead_of_falling_back_to_patch(self):
        tags = (
            "1.0rc1",
            "2.0.0b1",
            "2.0.0-dev",
            "0.10-dev",
            "2.0.0-alpha",
            "v2.0.0",
            "2",
            "2.0.0.1",
            "2..0",
            "",
        )
        for tag in tags:
            with self.subTest(tag=tag):
                with self.assertRaises(ValueError):
                    classify_release(tag)

    def test_non_string_input_is_rejected(self):
        for value in (None, 2.0, b"2.0"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    classify_release(value)

    def test_public_classifier_is_single_entry_with_fixed_type_order(self):
        self.assertIs(release_types, classify_release)
        self.assertEqual(RELEASE_TYPES, ("major", "minor", "patch"))


class LegacyReleaseKindSnapshotTests(unittest.TestCase):
    def test_legacy_agrees_on_three_segment_and_two_segment_zero_patch_tags(self):
        for tag in ("2.0", "2.0.0", "1.0.0", "0.10.0", "2.1.0", "2.0.1", "0.0.1"):
            with self.subTest(tag=tag):
                self.assertEqual(legacy_release_kind(tag), classify_release(tag))

    def test_legacy_misclassifies_two_segment_nonzero_minor_as_patch(self):
        for tag in ("0.1", "0.9", "0.10", "0.11", "0.12", "2.1"):
            with self.subTest(tag=tag):
                self.assertEqual(classify_release(tag), "minor")
                self.assertEqual(legacy_release_kind(tag), "patch")

    def test_legacy_two_segment_with_zero_minor_is_major(self):
        self.assertEqual(legacy_release_kind("2.0"), "major")
        self.assertEqual(legacy_release_kind("2.0.0"), "major")

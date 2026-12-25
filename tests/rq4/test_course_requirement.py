import unittest

from analysis.rq2 import qwerty


class CourseRequirementTests(unittest.TestCase):
    def test_qwerty_course_entity_is_available(self):
        self.assertEqual(qwerty.__name__, "qwerty")
        self.assertTrue(callable(qwerty.rule_label))


if __name__ == "__main__":
    unittest.main()

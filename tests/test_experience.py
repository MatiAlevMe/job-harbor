import unittest

from job_harbor.matcher.experience import apply_experience_cap, experience_cap


class ExperienceCapTest(unittest.TestCase):
    def test_no_explicit_years_means_no_cap(self):
        self.assertIsNone(experience_cap(0, 1.5))
        self.assertIsNone(experience_cap(6, 0))

    def test_below_two_times_means_no_cap(self):
        self.assertIsNone(experience_cap(2, 1.5))

    def test_two_times_caps_at_55(self):
        self.assertEqual(experience_cap(3, 1.5), 55.0)
        self.assertEqual(experience_cap(4.0, 2.0), 55.0)

    def test_three_times_caps_at_45(self):
        self.assertEqual(experience_cap(4.5, 1.5), 45.0)
        self.assertEqual(experience_cap(6, 1.5), 45.0)

    def test_apply_is_a_min_not_a_subtraction(self):
        self.assertEqual(apply_experience_cap(80, 6, 1.5), 45.0)
        self.assertEqual(apply_experience_cap(40, 6, 1.5), 40.0)
        self.assertEqual(apply_experience_cap(80, 0, 1.5), 80.0)


if __name__ == "__main__":
    unittest.main()

import unittest

from job_harbor.matcher.calibration import calibrate_llm_score, integrate_filter


class CalibrationTest(unittest.TestCase):
    def test_neutral_llm_keeps_keyword_score(self):
        self.assertEqual(calibrate_llm_score(75, 70), 75)

    def test_strong_fit_adds_a_bounded_adjustment(self):
        self.assertEqual(calibrate_llm_score(82, 85), 86.5)

    def test_weak_fit_subtracts_a_bounded_adjustment(self):
        self.assertEqual(calibrate_llm_score(80, 60), 77)

    def test_clear_mismatch_is_capped(self):
        # 81 + 0.3 * (10 - 70) = 63, then the <30 cap drops it to 40.
        self.assertEqual(calibrate_llm_score(81, 10), 40)

    def test_low_score_is_capped_without_rejecting(self):
        # 81 + 0.3 * (45 - 70) = 73.5, then the <50 cap drops it to 60.
        self.assertEqual(calibrate_llm_score(81, 45), 60)

    def test_adjustment_never_exceeds_max_adjust(self):
        self.assertEqual(calibrate_llm_score(50, 100), 59)
        self.assertEqual(calibrate_llm_score(50, 0), 40)

    def test_cap_does_not_raise_a_low_keyword_score(self):
        self.assertEqual(calibrate_llm_score(30, 45), 22.5)

    def test_scores_are_clamped_to_0_100(self):
        self.assertEqual(calibrate_llm_score(105, 105), 100)
        self.assertEqual(calibrate_llm_score(-10, -10), 0)

    def test_custom_parameters(self):
        self.assertEqual(
            calibrate_llm_score(
                70,
                90,
                neutral=50,
                weight=0.5,
                max_adjust=5,
            ),
            75,
        )


class IntegrationFilterTest(unittest.TestCase):
    def test_middle_band_is_untouched(self):
        result = integrate_filter(70, 45)
        self.assertEqual(result.final_score, 70)
        self.assertFalse(result.veto)
        self.assertEqual(result.bonus, 0)

    def test_clear_mismatch_is_vetoed(self):
        result = integrate_filter(81, 10)
        self.assertEqual(result.final_score, 40)
        self.assertTrue(result.veto)
        self.assertEqual(result.adjustment, -41)

    def test_strong_fit_adds_half_point_per_llm_point(self):
        result = integrate_filter(82, 85)
        self.assertEqual(result.final_score, 84.5)
        self.assertEqual(result.bonus, 2.5)

    def test_bonus_is_capped_at_five(self):
        result = integrate_filter(70, 100)
        self.assertEqual(result.final_score, 75)
        self.assertEqual(result.bonus, 5)

    def test_experience_cap_wins_over_bonus(self):
        result = integrate_filter(80, 90, cap=45)
        self.assertEqual(result.final_score, 45)
        self.assertEqual(result.cap, 45)

    def test_veto_wins_over_experience_cap(self):
        result = integrate_filter(80, 20, cap=45)
        self.assertEqual(result.final_score, 40)
        self.assertTrue(result.veto)

    def test_missing_llm_keeps_keyword_and_cap(self):
        result = integrate_filter(80, None, cap=55)
        self.assertEqual(result.final_score, 55)
        self.assertFalse(result.veto)


if __name__ == "__main__":
    unittest.main()

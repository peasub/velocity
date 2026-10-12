from velocity.studies.stats import WeekTest, verdict, week_bootstrap


def test_a_clear_positive_effect_passes_and_noise_does_not() -> None:
    strong = week_bootstrap([0.01 + 0.001 * (i % 5) for i in range(100)])
    assert strong.lo > 0 and strong.p_two_sided < 0.01
    assert verdict(strong, strong) == "PASS"
    noise = week_bootstrap([(-1) ** i * 0.01 for i in range(100)])
    assert noise.lo < 0 < noise.hi and noise.p_two_sided > 0.5
    assert verdict(noise, noise) == "FAIL"  # mean is exactly 0 here


def test_robustness_failure_blocks_a_pass() -> None:
    strong = week_bootstrap([0.01] * 50 + [0.02] * 50)
    weak = WeekTest(100, 0.001, -0.002, 0.004, 0.5)
    assert verdict(strong, weak) == "INCONCLUSIVE"


def test_too_few_weeks_is_inconclusive() -> None:
    assert verdict(week_bootstrap([0.5]), week_bootstrap([0.5])) == "INCONCLUSIVE"

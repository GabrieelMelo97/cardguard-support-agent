"""Automated CI tests for the 2-Level Evals Pyramid (20 Golden Cases + Judge Calibration)."""

from evals.run_evals import run_all_evals


def test_golden_evals_and_judge_calibration_pass() -> None:
    report, all_green = run_all_evals(save_report_path=None)
    assert report["level_1_deterministic"]["total_cases"] == 20
    assert report["level_1_deterministic"]["pass_rate"] == 1.0, report["failed_cases"]
    assert report["level_2_judge_calibration"]["tpr"] >= 0.85
    assert report["level_2_judge_calibration"]["tnr"] >= 0.85
    assert report["level_2_judge_calibration"]["calibrated_ok"] is True
    assert all_green is True

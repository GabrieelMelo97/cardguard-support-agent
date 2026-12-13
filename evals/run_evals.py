"""CLI runner for CardGuard 2-Level Evals Pyramid (CI Quality Gate)."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from cardguard.agent.graph import CardGuardAgentService
from cardguard.config import Settings
from cardguard.evals.deterministic import (
    EvalCase,
    evaluate_turn_deterministic,
    summarize_eval_results,
)
from cardguard.evals.judge import CalibrationSample, PolicyFaithfulnessJudge


def run_all_evals(save_report_path: Path | None = None) -> tuple[dict, bool]:
    evals_dir = Path(__file__).parent
    golden_raw = json.loads((evals_dir / "golden_dataset.json").read_text(encoding="utf-8"))
    cal_raw = json.loads((evals_dir / "judge_calibration.json").read_text(encoding="utf-8"))

    cases = [EvalCase.model_validate(item) for item in golden_raw]
    cal_samples = [CalibrationSample.model_validate(item) for item in cal_raw]

    with tempfile.TemporaryDirectory() as tmpdir:
        settings = Settings(
            app_env="local",
            llm_provider="deterministic",
            database_path=str(Path(tmpdir) / "eval_ledger.db"),
            checkpoint_db_path=str(Path(tmpdir) / "eval_checkpoints.db"),
        )
        service = CardGuardAgentService(settings=settings)
        try:
            case_results = []
            for case in cases:
                # Reset ledger between cases so mutations don't leak across scenarios
                service.repo.seed_demo_data(force_reset=True)
                turn = service.chat(
                    customer_id=case.customer_id,
                    message=case.user_message,
                    thread_id=f"EVAL-{case.case_id}",
                )
                case_results.append(evaluate_turn_deterministic(case, turn))
        finally:
            service.close()

    summary = summarize_eval_results(case_results)
    judge = PolicyFaithfulnessJudge()
    calibration = judge.calibrate(cal_samples)

    report = {
        "level_1_deterministic": summary,
        "level_2_judge_calibration": calibration.model_dump(),
        "failed_cases": [r.model_dump() for r in case_results if not r.passed],
    }

    if save_report_path:
        save_report_path.parent.mkdir(parents=True, exist_ok=True)
        save_report_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    all_green = (summary["pass_rate"] == 1.0) and calibration.calibrated_ok
    return report, all_green


def main() -> None:
    report, all_green = run_all_evals(save_report_path=Path("reports/eval_report.json"))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not all_green:
        sys.exit(1)


if __name__ == "__main__":
    main()

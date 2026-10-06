"""CLI runner script for PR-Pilot evaluation benchmarks."""

import argparse
import asyncio
import sys
from pathlib import Path

from evaluation.runner import EvaluationRunner

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


async def main_async(args: argparse.Namespace) -> int:
    """Execute evaluation asynchronously."""
    runner = EvaluationRunner(
        results_dir=Path(args.results_dir) if args.results_dir else None,
        reports_dir=Path(args.reports_dir) if args.reports_dir else None,
        llm_mode=args.mode,
    )

    if args.all:
        benchmarks_to_run = [f"BM-{idx:03d}" for idx in range(1, 11)]
        print(f"Executing aggregate evaluation across {len(benchmarks_to_run)} benchmarks...")
        print("=" * 70)
        results = []
        for bm_id in benchmarks_to_run:
            print(f"\n>>> Running {bm_id}...")
            try:
                benchmark = runner.load_benchmark(bm_id)
                res = await runner.run(benchmark)
                results.append(res)
                verdict = "PASS" if res.success else "FAIL"
                print(
                    f"    [{verdict}] {bm_id}: {res.completion_status} | "
                    f"Tests {res.tests_before}->{res.tests_after} | "
                    f"Diff: {res.diff_size} lines | Time: {res.duration_seconds:.2f}s"
                )
            except Exception as e:
                print(f"    [ERROR] {bm_id}: Failed execution: {e}", file=sys.stderr)

        print("\n" + "=" * 70)
        aggregate_report = runner.generate_aggregate_report(results)
        success_count = sum(1 for r in results if r.success)
        print(f"Aggregate Evaluation Completed: {success_count}/{len(results)} Succeeded")
        print(f"Consolidated Report: {aggregate_report}")
        csv_filename = "live_summary.csv" if runner.llm_mode == "live" else "summary.csv"
        print(f"Results CSV:         {runner.results_dir / csv_filename}")
        return 0 if success_count == len(results) else 1

    print(f"Loading benchmark: {args.benchmark}...")
    try:
        benchmark = runner.load_benchmark(args.benchmark)
    except Exception as e:
        print(f"Error loading benchmark '{args.benchmark}': {e}", file=sys.stderr)
        return 1

    print(f"Executing real PR-Pilot evaluation pipeline for: {benchmark.benchmark_id}")
    print(f"Category: {benchmark.category} | Difficulty: {benchmark.difficulty}")
    print(f"Task: {benchmark.issue_title}")
    print("-" * 60)

    result = await runner.run(benchmark)

    print("-" * 60)
    print("EVALUATION RESULT SUMMARY:")
    print(f"  Benchmark ID:             {result.benchmark_id}")
    print(f"  Run ID:                   {result.run_id}")
    print(f"  Status:                   {result.completion_status}")
    print(f"  Success:                  {result.success}")
    print(f"  Tests Before / After:     {result.tests_before} -> {result.tests_after}")
    print(f"  Expected Tests Passed:    {result.expected_tests_passed}")
    print(f"  Correct Files Changed:    {result.correct_files_changed}")
    print(f"  Unnecessary Files:        {len(result.unnecessary_files_changed)}")
    print(f"  Diff Size (lines):        {result.diff_size}")
    print(f"  Tool Calls:               {result.tool_calls}")
    print(f"  Sandbox Executions:       {result.sandbox_executions}")
    print(f"  Duration:                 {result.duration_seconds:.2f}s")
    print(f"  PR / Branch Prepared:     {result.pr_creation_success}")
    print("-" * 60)
    print(f"Artifacts stored in: {runner.results_dir}")
    print(f"Report stored in:    {runner.reports_dir}")

    return 0 if result.success else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="PR-Pilot Benchmark Evaluation Harness")
    parser.add_argument(
        "--benchmark",
        "-b",
        default="BM-001",
        help="Benchmark identifier or path (default: BM-001)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Execute all 10 benchmarks (BM-001 through BM-010)",
    )
    parser.add_argument(
        "--results-dir",
        default=None,
        help="Directory to save machine-readable results",
    )
    parser.add_argument(
        "--reports-dir",
        default=None,
        help="Directory to save human-readable reports",
    )
    parser.add_argument(
        "--mode",
        choices=["deterministic", "live"],
        default="deterministic",
        help="LLM execution mode: 'deterministic' (hardcoded tests) or 'live' (real Gemini calls)",
    )

    args = parser.parse_args()
    code = asyncio.run(main_async(args))
    sys.exit(code)


if __name__ == "__main__":
    main()

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from app.agent.loop import SelfCorrectionLoop
from app.sandbox.docker_runner import DockerSandboxRunner

BENCHMARK_CASES = [
    {
        "id": "off_by_one_slice",
        "files": {
            "utils.py": (
                "def get_last_n(items: list, n: int) -> list:\n"
                "    if n <= 0:\n"
                "        return []\n"
                "    return items[-n + 1:]\n"
            ),
            "test_utils.py": (
                "from utils import get_last_n\n\n"
                "def test_get_last_n():\n"
                "    assert get_last_n([1, 2, 3, 4, 5], 3) == [3, 4, 5]\n"
                "    assert get_last_n([10, 20], 1) == [20]\n"
            ),
        },
    },
    {
        "id": "zero_division_guard",
        "files": {
            "stats.py": (
                "def safe_average(nums: list[float]) -> float:\n"
                "    return sum(nums) / len(nums)\n"
            ),
            "test_stats.py": (
                "from stats import safe_average\n\n"
                "def test_safe_average():\n"
                "    assert safe_average([10, 20, 30]) == 20.0\n"
                "    assert safe_average([]) == 0.0\n"
            ),
        },
    },
    {
        "id": "mutable_default_arg",
        "files": {
            "bag.py": (
                "def add_tag(tag: str, tags: list[str] = []) -> list[str]:\n"
                "    tags.append(tag)\n"
                "    return tags\n"
            ),
            "test_bag.py": (
                "from bag import add_tag\n\n"
                "def test_add_tag_isolated():\n"
                "    first = add_tag('alpha')\n"
                "    second = add_tag('beta')\n"
                "    assert first == ['alpha']\n"
                "    assert second == ['beta']\n"
            ),
        },
    },
    {
        "id": "palindrome_case_bug",
        "files": {
            "text_ops.py": (
                "def is_palindrome(s: str) -> bool:\n"
                "    cleaned = ''.join(ch for ch in s if ch.isalnum())\n"
                "    return cleaned == cleaned[::-1]\n"
            ),
            "test_text_ops.py": (
                "from text_ops import is_palindrome\n\n"
                "def test_is_palindrome():\n"
                "    assert is_palindrome('RaceCar') is True\n"
                "    assert is_palindrome('A man, a plan, a canal: Panama') is True\n"
                "    assert is_palindrome('hello') is False\n"
            ),
        },
    },
    {
        "id": "discount_boundary_bug",
        "files": {
            "pricing.py": (
                "def apply_bulk_discount(total: float, qty: int) -> float:\n"
                "    if qty > 10:\n"
                "        return round(total * 0.9, 2)\n"
                "    return total\n"
            ),
            "test_pricing.py": (
                "from pricing import apply_bulk_discount\n\n"
                "def test_bulk_discount_inclusive_ten():\n"
                "    assert apply_bulk_discount(100.0, 10) == 90.0\n"
                "    assert apply_bulk_discount(100.0, 9) == 100.0\n"
            ),
        },
    },
    {
        "id": "missing_dict_key_error",
        "files": {
            "config_reader.py": (
                "def extract_timeout(cfg: dict) -> int:\n"
                "    return int(cfg['network']['timeout'])\n"
            ),
            "test_config_reader.py": (
                "from config_reader import extract_timeout\n\n"
                "def test_extract_timeout_defaults():\n"
                "    assert extract_timeout({'network': {'timeout': 15}}) == 15\n"
                "    assert extract_timeout({}) == 30\n"
            ),
        },
    },
]


@dataclass
class CaseMetric:
    case_id: str
    fixed: bool
    first_pass_fixed: bool
    attempts_used: int
    latency_seconds: float
    root_cause: str


def _init_temp_repo(runner: DockerSandboxRunner, files: dict[str, str]) -> str:
    import tempfile

    repo_dir = str(Path(tempfile.mkdtemp(prefix="pr_eval_")).resolve())
    for rel_path, content in files.items():
        target = Path(repo_dir) / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    runner.client.containers.run(
        image=runner.image,
        command=[
            "sh",
            "-c",
            "git init && git config user.email eval@example.com && "
            "git config user.name Eval && git add . && git commit -m 'buggy baseline'",
        ],
        volumes={repo_dir: {"bind": "/workspace", "mode": "rw"}},
        working_dir="/workspace",
        network_mode="none",
        remove=True,
    )
    return repo_dir


def run_benchmark() -> None:
    runner = DockerSandboxRunner()
    agent = SelfCorrectionLoop(max_attempts=3)
    metrics: list[CaseMetric] = []

    print(f"Running evaluation across {len(BENCHMARK_CASES)} buggy repositories...\n")
    for case in BENCHMARK_CASES:
        case_id = case["id"]
        repo_dir = _init_temp_repo(runner, case["files"])
        try:
            initial = runner.run_tests(repo_dir)
            t0 = time.perf_counter()
            res = agent.run(repo_dir=repo_dir, initial_traceback=initial.output)
            elapsed = round(time.perf_counter() - t0, 2)

            metrics.append(
                CaseMetric(
                    case_id=case_id,
                    fixed=res.fixed,
                    first_pass_fixed=(res.fixed and res.attempts_used == 1),
                    attempts_used=res.attempts_used,
                    latency_seconds=elapsed,
                    root_cause=res.root_cause,
                )
            )
            print(
                f"[{case_id}] fixed={res.fixed} | attempts={res.attempts_used} | "
                f"latency={elapsed}s"
            )
        finally:
            runner.cleanup(repo_dir)

    total = len(metrics)
    fixed_count = sum(1 for m in metrics if m.fixed)
    first_pass_count = sum(1 for m in metrics if m.first_pass_fixed)
    avg_latency = round(sum(m.latency_seconds for m in metrics) / total, 2)
    avg_attempts = round(sum(m.attempts_used for m in metrics) / total, 2)

    summary = {
        "total_cases": total,
        "first_pass_fix_rate_pct": round((first_pass_count / total) * 100, 1),
        "three_retry_fix_rate_pct": round((fixed_count / total) * 100, 1),
        "avg_resolution_latency_s": avg_latency,
        "avg_attempts_used": avg_attempts,
        "cases": [asdict(m) for m in metrics],
    }

    out_path = Path("benchmarks/results.json")
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("\n=== BENCHMARK SUMMARY ===")
    print(f"Total Cases          : {total}")
    print(f"First-Pass Fix Rate  : {summary['first_pass_fix_rate_pct']}% ({first_pass_count}/{total})")
    print(f"3-Retry Fix Rate     : {summary['three_retry_fix_rate_pct']}% ({fixed_count}/{total})")
    print(f"Avg Resolution Time  : {avg_latency}s")
    print(f"Avg Attempts Used    : {avg_attempts}")
    print(f"Saved detailed report to {out_path}")


if __name__ == "__main__":
    run_benchmark()
import redis
from rq import Queue
from app.agent.loop import SelfCorrectionLoop
from app.config import settings
from app.github_client.pr_commenter import PRCommenter
from app.sandbox.docker_runner import DockerSandboxRunner

redis_conn = redis.from_url(settings.redis_url)
pr_queue = Queue("pr_debug_jobs", connection=redis_conn)


def process_pr_job(pr_data: dict) -> dict:
    """Background worker entrypoint: runs pytest in Docker, self-heals failures, and comments on the PR."""
    repo_name = pr_data["repo_full_name"]
    pr_number = pr_data["pr_number"]
    clone_url = pr_data["clone_url"]
    branch = pr_data["head_branch"]
    installation_id = pr_data.get("installation_id")

    print(f"[WORKER] Starting job for {repo_name} PR #{pr_number} (branch: {branch})")
    runner = DockerSandboxRunner()
    repo_dir = None
    try:
        repo_dir = runner.clone_pr(clone_url=clone_url, branch=branch)
        result = runner.run_tests(repo_dir=repo_dir)
        print(
            f"[WORKER] PR #{pr_number} initial tests | "
            f"passed={result.passed} | exit_code={result.exit_code}"
        )

        if result.passed:
            return {
                "pr_number": pr_number,
                "status": "passed",
                "attempts_used": 0,
                "root_cause": "",
                "unified_diff": "",
                "comment_url": "",
            }

        if result.exit_code == 5:
            print(f"[WORKER] PR #{pr_number} has no pytest test suite (exit_code=5); skipping repair.")
            return {
                "pr_number": pr_number,
                "status": "no_tests",
                "attempts_used": 0,
                "root_cause": "",
                "unified_diff": "",
                "comment_url": "",
            }

        agent_loop = SelfCorrectionLoop(max_attempts=3)
        loop_result = agent_loop.run(repo_dir=repo_dir, initial_traceback=result.output)
        print(
            f"[WORKER] PR #{pr_number} repair finished | "
            f"fixed={loop_result.fixed} | attempts={loop_result.attempts_used}"
        )

        comment_url = ""
        try:
            commenter = PRCommenter(installation_id=installation_id)
            comment_url = commenter.post_review_comment(repo_name, pr_number, loop_result)
            print(f"[WORKER] Posted PR review comment: {comment_url}")
        except Exception as exc:
            print(f"[WORKER] Skipping PR comment ({exc})")

        return {
            "pr_number": pr_number,
            "status": "fixed" if loop_result.fixed else "unfixed",
            "attempts_used": loop_result.attempts_used,
            "root_cause": loop_result.root_cause,
            "unified_diff": loop_result.unified_diff,
            "comment_url": comment_url,
        }
    finally:
        if repo_dir:
            DockerSandboxRunner.cleanup(repo_dir)
import os
from pathlib import Path
from github import Auth, Github, GithubIntegration
from app.agent.loop import DebugLoopResult
from app.config import settings


class PRCommenter:
    """Posts verified patch proposals and root-cause summaries to GitHub Pull Requests."""

    def __init__(self, installation_id: int | None = None):
        self.gh = self._authenticate(installation_id)

    @staticmethod
    def _authenticate(installation_id: int | None) -> Github:
        token = os.getenv("GITHUB_TOKEN", "").strip()
        if token:
            return Github(auth=Auth.Token(token))

        key_path = Path(settings.github_private_key_path)
        if settings.github_app_id and installation_id and key_path.is_file():
            private_key = key_path.read_text(encoding="utf-8")
            app_auth = Auth.AppAuth(int(settings.github_app_id), private_key)
            gi = GithubIntegration(auth=app_auth)
            return gi.get_github_for_installation(installation_id)

        raise RuntimeError(
            "GitHub credentials missing: set GITHUB_TOKEN in .env or configure GITHUB_APP_ID + private-key.pem."
        )

    @staticmethod
    def format_comment(result: DebugLoopResult) -> str:
        if result.fixed:
            status_badge = f"Verified Fix (Passed on attempt {result.attempts_used}/3)"
            diff_section = f"### Proposed Verified Patch\n```diff\n{result.unified_diff.strip()}\n```"
        else:
            status_badge = f"Unresolved After {result.attempts_used} Attempts"
            diff_section = (
                "### Last Attempted Diff (Did Not Pass All Tests)\n"
                f"```diff\n{result.unified_diff.strip()}\n```"
                if result.unified_diff.strip()
                else ""
            )

        parts = [
            f"## Autonomous PR Debugger — {status_badge}",
            f"### Root Cause\n{result.root_cause}",
        ]
        if diff_section:
            parts.append(diff_section)
        return "\n\n".join(parts)

    def post_review_comment(self, repo_full_name: str, pr_number: int, result: DebugLoopResult) -> str:
        """Posts the formatted diagnostic comment on the Pull Request and returns the comment URL."""
        repo = self.gh.get_repo(repo_full_name)
        pr = repo.get_pull(pr_number)
        comment = pr.create_issue_comment(self.format_comment(result))
        return comment.html_url
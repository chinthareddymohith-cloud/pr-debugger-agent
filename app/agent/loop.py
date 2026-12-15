import time
from dataclasses import dataclass
from google import genai
from google.genai import errors, types
from app.agent.prompts import PatchProposal, SYSTEM_PROMPT, build_debug_prompt
from app.config import settings
from app.parser.ast_extractor import ASTContextExtractor
from app.sandbox.docker_runner import DockerSandboxRunner
from app.sandbox.patcher import DiffPatcher


@dataclass
class DebugLoopResult:
    fixed: bool
    attempts_used: int
    root_cause: str
    unified_diff: str
    final_test_output: str


class SelfCorrectionLoop:
    """Runs up to max_attempts of: AST extract -> Gemini diff -> git apply -> pytest."""

    def __init__(
        self,
        max_attempts: int = 3,
        models: tuple[str, ...] = ("gemini-3.5-flash-lite", "gemini-3.5-flash"),
    ):
        self.max_attempts = max_attempts
        self.models = models
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.extractor = ASTContextExtractor()
        self.patcher = DiffPatcher()
        self.runner = DockerSandboxRunner()

    def _reset_repo(self, repo_dir: str) -> None:
        self.runner.client.containers.run(
            image=self.runner.image,
            command=["sh", "-c", "git checkout -- . && git clean -fd"],
            volumes={str(repo_dir): {"bind": "/workspace", "mode": "rw"}},
            working_dir="/workspace",
            network_mode="none",
            remove=True,
        )

    def _call_gemini(self, user_prompt: str) -> PatchProposal:
        """Calls Gemini with automatic retry and model fallback on transient 503/429 errors."""
        last_exc: Exception | None = None
        for model_name in self.models:
            for retry in range(3):
                try:
                    response = self.client.models.generate_content(
                        model=model_name,
                        contents=user_prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            response_mime_type="application/json",
                            response_schema=PatchProposal,
                            temperature=0.2,
                        ),
                    )
                    return PatchProposal.model_validate_json(response.text)
                except errors.APIError as exc:
                    last_exc = exc
                    if exc.code in {429, 500, 503}:
                        wait_s = 2 ** (retry + 1)
                        print(f"[AGENT] {model_name} temporary error ({exc.code}), retrying in {wait_s}s...")
                        time.sleep(wait_s)
                        continue
                    raise
        raise last_exc or RuntimeError("All Gemini models failed")

    def run(self, repo_dir: str, initial_traceback: str) -> DebugLoopResult:
        current_traceback = initial_traceback
        previous_attempts: list[dict] = []
        last_root_cause = ""
        last_diff = ""

        for attempt in range(1, self.max_attempts + 1):
            print(f"[AGENT] Attempt {attempt}/{self.max_attempts}: extracting AST context...")
            contexts = self.extractor.extract_from_traceback(current_traceback, repo_dir)
            user_prompt = build_debug_prompt(current_traceback, contexts, previous_attempts)

            proposal = self._call_gemini(user_prompt)
            last_root_cause = proposal.root_cause
            last_diff = proposal.unified_diff

            self._reset_repo(repo_dir)
            applied, apply_msg = self.patcher.apply_patch(repo_dir, proposal.unified_diff)
            if not applied:
                print(f"[AGENT] Attempt {attempt} patch apply failed: {apply_msg}")
                previous_attempts.append({"diff": proposal.unified_diff, "error": apply_msg})
                continue

            syntax_ok, syntax_msg = self.patcher.validate_python_syntax(repo_dir, proposal.modified_files)
            if not syntax_ok:
                print(f"[AGENT] Attempt {attempt} syntax check failed: {syntax_msg}")
                previous_attempts.append({"diff": proposal.unified_diff, "error": syntax_msg})
                continue

            test_res = self.runner.run_tests(repo_dir)
            if test_res.passed:
                print(f"[AGENT] Verified fix on attempt {attempt}!")
                return DebugLoopResult(
                    fixed=True,
                    attempts_used=attempt,
                    root_cause=proposal.root_cause,
                    unified_diff=proposal.unified_diff,
                    final_test_output=test_res.output,
                )

            print(f"[AGENT] Attempt {attempt} tests still failing (exit={test_res.exit_code})")
            current_traceback = test_res.output
            previous_attempts.append(
                {
                    "diff": proposal.unified_diff,
                    "error": f"pytest failed (exit {test_res.exit_code}):\n{test_res.output[-1500:]}",
                }
            )

        return DebugLoopResult(
            fixed=False,
            attempts_used=self.max_attempts,
            root_cause=last_root_cause,
            unified_diff=last_diff,
            final_test_output=current_traceback,
        )
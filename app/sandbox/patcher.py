import ast
from pathlib import Path
import docker
from docker.errors import ContainerError


class DiffPatcher:
    """Applies unified diffs inside the sandbox container and validates Python syntax."""

    def __init__(self, image: str = "pr-sandbox:latest"):
        self.client = docker.from_env()
        self.image = image

    def apply_patch(self, repo_dir: str, unified_diff: str) -> tuple[bool, str]:
        """Writes unified_diff to a temp patch file in repo_dir and runs `git apply` inside Docker."""
        repo_path = Path(repo_dir).resolve()
        patch_file = repo_path / ".agent_fix.patch"
        normalized_diff = unified_diff.strip() + "\n"
        patch_file.write_text(normalized_diff, encoding="utf-8")

        try:
            self.client.containers.run(
                image=self.image,
                command=["git", "apply", "--whitespace=fix", ".agent_fix.patch"],
                volumes={str(repo_path): {"bind": "/workspace", "mode": "rw"}},
                working_dir="/workspace",
                network_mode="none",
                remove=True,
                stderr=True,
                stdout=True,
            )
            return True, "Patch applied cleanly."
        except ContainerError as exc:
            err = exc.stderr.decode("utf-8", errors="replace") if exc.stderr else str(exc)
            return False, f"git apply failed: {err}"
        finally:
            if patch_file.exists():
                patch_file.unlink()

    @staticmethod
    def validate_python_syntax(repo_dir: str, modified_files: list[str]) -> tuple[bool, str]:
        """Checks AST syntax validity on all modified Python files."""
        repo_path = Path(repo_dir).resolve()
        for rel_path in modified_files:
            if not rel_path.endswith(".py"):
                continue
            target = (repo_path / rel_path).resolve()
            if not target.is_file():
                continue
            try:
                ast.parse(target.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                return False, f"SyntaxError in {rel_path}:{exc.lineno}: {exc.msg}"
        return True, "Syntax valid."
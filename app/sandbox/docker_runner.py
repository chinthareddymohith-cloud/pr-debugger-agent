import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
import docker
from docker.errors import DockerException


@dataclass
class TestRunResult:
    passed: bool
    exit_code: int
    output: str
    repo_dir: str


class DockerSandboxRunner:
    def __init__(self, image: str = "pr-sandbox:latest"):
        self.client = docker.from_env()
        self.image = image

    def clone_pr(self, clone_url: str, branch: str) -> str:
        """Clones the PR branch into a temp directory using git inside the Docker image."""
        temp_dir = tempfile.mkdtemp(prefix="pr_sandbox_")
        self.client.containers.run(
            image=self.image,
            command=["git", "clone", "--depth", "1", "--branch", branch, clone_url, "/workspace"],
            volumes={str(Path(temp_dir).resolve()): {"bind": "/workspace", "mode": "rw"}},
            working_dir="/workspace",
            remove=True,
        )
        return temp_dir

    def run_tests(self, repo_dir: str, test_cmd: str = "pytest -q --tb=short") -> TestRunResult:
        container = None
        try:
            container = self.client.containers.run(
                image=self.image,
                command=["sh", "-c", test_cmd],
                volumes={str(Path(repo_dir).resolve()): {"bind": "/workspace", "mode": "rw"}},
                working_dir="/workspace",
                network_mode="none",
                mem_limit="512m",
                cpu_quota=50000,
                detach=True,
            )
            result = container.wait(timeout=60)
            exit_code = result.get("StatusCode", -1)
            logs = container.logs(stdout=True, stderr=True).decode("utf-8", errors="replace")
            return TestRunResult(
                passed=(exit_code == 0),
                exit_code=exit_code,
                output=logs,
                repo_dir=repo_dir,
            )
        except DockerException as exc:
            return TestRunResult(
                passed=False,
                exit_code=-1,
                output=f"Docker execution error: {exc}",
                repo_dir=repo_dir,
            )
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except DockerException:
                    pass

    @staticmethod
    def cleanup(repo_dir: str) -> None:
        shutil.rmtree(repo_dir, ignore_errors=True)
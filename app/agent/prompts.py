from pydantic import BaseModel, Field
from app.parser.ast_extractor import CodeContext


class PatchProposal(BaseModel):
    root_cause: str = Field(description="Concise explanation of why the tests failed.")
    modified_files: list[str] = Field(description="Relative file paths modified by the diff.")
    unified_diff: str = Field(
        description="Valid standard git unified diff (with --- a/file and +++ b/file headers) that fixes the bug."
    )


SYSTEM_PROMPT = """You are an autonomous senior Python debugging engineer.
Given a failing pytest traceback and the extracted AST functions/classes involved, diagnose the root cause and produce a minimal, accurate unified diff that fixes the bug without breaking existing behavior.

Rules:
1. Output valid standard unified diff format with `--- a/<path>` and `+++ b/<path>` headers and accurate `@@ -start,count +start,count @@` hunk headers.
2. Only modify files inside the repository. Do not modify tests unless the test itself has an obvious typo; fix the underlying implementation bug.
3. Keep changes minimal, idiomatic, and preserve existing function signatures."""


def build_debug_prompt(
    traceback_text: str,
    contexts: list[CodeContext],
    previous_attempts: list[dict] | None = None,
) -> str:
    sections = [
        "### Failing Pytest Output",
        f"```\n{traceback_text[-4000:]}\n```",
        "### Relevant AST Code Context",
    ]

    if contexts:
        for ctx in contexts:
            sections.append(
                f"**File:** `{ctx.file_path}` (line {ctx.line_number}, symbol `{ctx.symbol_name}`)\n"
                f"```python\n{ctx.source_code}\n```"
            )
    else:
        sections.append("No specific AST symbols matched; inspect the traceback file paths directly.")

    if previous_attempts:
        sections.append("### Previous Failed Patch Attempts (Do Not Repeat These Mistakes)")
        for idx, attempt in enumerate(previous_attempts, start=1):
            sections.append(
                f"**Attempt {idx} Error:** {attempt['error']}\n"
                f"**Attempt {idx} Diff:**\n```diff\n{attempt['diff']}\n```"
            )

    return "\n\n".join(sections)
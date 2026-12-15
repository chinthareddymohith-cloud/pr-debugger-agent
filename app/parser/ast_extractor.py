import re
from dataclasses import dataclass
from pathlib import Path
from tree_sitter import Language, Parser
import tree_sitter_python as tspython

PY_LANGUAGE = Language(tspython.language())


@dataclass
class CodeContext:
    file_path: str
    line_number: int
    symbol_name: str
    source_code: str


class ASTContextExtractor:
    """Parses pytest tracebacks and extracts failing functions/classes via Tree-sitter."""

    TRACEBACK_PATTERN = re.compile(r'([\w./\\-]+\.py):(\d+):')

    def __init__(self):
        self.parser = Parser(PY_LANGUAGE)

    def parse_traceback_locations(self, traceback_text: str, repo_dir: str) -> list[tuple[str, int]]:
        """Extracts unique (relative_file_path, line_number) pairs that exist inside repo_dir."""
        repo_root = Path(repo_dir).resolve()
        seen: set[tuple[str, int]] = set()
        locations: list[tuple[str, int]] = []

        for raw_path, line_str in self.TRACEBACK_PATTERN.findall(traceback_text):
            clean_path = raw_path.replace("\\", "/")
            if clean_path.startswith("/workspace/"):
                clean_path = clean_path.removeprefix("/workspace/")

            candidate = (repo_root / clean_path).resolve()
            if candidate.is_file() and str(candidate).startswith(str(repo_root)):
                loc = (clean_path, int(line_str))
                if loc not in seen:
                    seen.add(loc)
                    locations.append(loc)

        return locations

    def extract_symbol_at_line(self, file_path: Path, line_number: int) -> tuple[str, str]:
        """Returns (symbol_name, source_snippet) for the enclosing function or class at 1-based line_number."""
        source_bytes = file_path.read_bytes()
        tree = self.parser.parse(source_bytes)
        target_row = max(0, line_number - 1)

        best_node = None

        def walk(node):
            nonlocal best_node
            if node.start_point[0] <= target_row <= node.end_point[0]:
                if node.type in {"function_definition", "class_definition"}:
                    best_node = node
                for child in node.children:
                    walk(child)

        walk(tree.root_node)

        if best_node is None:
            lines = source_bytes.decode("utf-8", errors="replace").splitlines()
            start = max(0, target_row - 5)
            end = min(len(lines), target_row + 6)
            return ("module_snippet", "\n".join(lines[start:end]))

        name_node = best_node.child_by_field_name("name")
        symbol_name = name_node.text.decode("utf-8") if name_node else best_node.type
        snippet = source_bytes[best_node.start_byte : best_node.end_byte].decode("utf-8", errors="replace")
        return (symbol_name, snippet)

    def extract_from_traceback(self, traceback_text: str, repo_dir: str) -> list[CodeContext]:
        """Main entrypoint: maps a pytest traceback to targeted AST code snippets."""
        repo_root = Path(repo_dir).resolve()
        contexts: list[CodeContext] = []

        for rel_path, line_no in self.parse_traceback_locations(traceback_text, repo_dir):
            full_path = repo_root / rel_path
            symbol_name, snippet = self.extract_symbol_at_line(full_path, line_no)
            contexts.append(
                CodeContext(
                    file_path=rel_path,
                    line_number=line_no,
                    symbol_name=symbol_name,
                    source_code=snippet,
                )
            )

        return contexts
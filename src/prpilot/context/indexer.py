import ast
import logging
from pathlib import Path
from typing import Any

from prpilot.context.models import Symbol

logger = logging.getLogger(__name__)


class PythonSymbolIndexer:
    def __init__(self, workspace_path: Path):
        self.workspace_path = workspace_path.resolve()

    def _check_path(self, path: Path) -> None:
        if not path.resolve().is_relative_to(self.workspace_path):
            raise ValueError(f"Path traversal attempt: {path}")

    def index_directory(self) -> dict[str, list[Symbol]]:
        """Walks the Python files in the workspace and returns a comprehensive symbol map."""
        symbol_map = {}
        for path in self.workspace_path.rglob("*.py"):
            if ".git" in path.parts:
                continue

            rel_path = path.relative_to(self.workspace_path).as_posix()
            symbols = self.index_file(path)
            if symbols:
                symbol_map[rel_path] = symbols

        return symbol_map

    def index_file(self, file_path: Path) -> list[Symbol]:
        """Parses a single Python file to extract symbols."""
        self._check_path(file_path)

        if not file_path.exists() or not file_path.is_file():
            return []

        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
            tree = ast.parse(content, filename=file_path.name)
            return self._extract_symbols(tree)
        except SyntaxError as e:
            logger.warning(f"Syntax error indexing {file_path}: {e}")
            return []
        except Exception as e:
            logger.error(f"Error indexing {file_path}: {e}")
            return []

    def _extract_symbols(self, tree: ast.AST) -> list[Symbol]:
        symbols = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef):
                symbols.append(self._parse_class(node))
            elif isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                symbols.append(self._parse_function(node))
        return symbols

    def _parse_class(self, node: ast.ClassDef) -> Symbol:
        methods = []
        for child in node.body:
            if isinstance(child, ast.FunctionDef) or isinstance(child, ast.AsyncFunctionDef):
                methods.append(self._parse_function(child, kind="method"))

        # Approximate end line
        end_line = getattr(node, "end_lineno", None) or node.lineno

        bases = []
        for base in node.bases:
            if isinstance(base, ast.Name):
                bases.append(base.id)
            elif isinstance(base, ast.Attribute):
                bases.append(base.attr)

        signature = f"class {node.name}"
        if bases:
            signature += f"({', '.join(bases)})"

        return Symbol(
            name=node.name,
            kind="class",
            start_line=node.lineno,
            end_line=end_line,
            signature=signature,
            docstring=ast.get_docstring(node),
            methods=methods,
        )

    def _parse_function(self, node: Any, kind: str = "function") -> Symbol:
        end_line = getattr(node, "end_lineno", None) or node.lineno

        # Build simple signature string
        args = []
        for a in node.args.args:
            args.append(a.arg)
        if node.args.vararg:
            args.append(f"*{node.args.vararg.arg}")
        if node.args.kwarg:
            args.append(f"**{node.args.kwarg.arg}")

        async_prefix = "async " if isinstance(node, ast.AsyncFunctionDef) else ""
        signature = f"{async_prefix}def {node.name}({', '.join(args)})"

        if getattr(node, "returns", None):
            signature += " -> ..."  # Simplify return type hint

        return Symbol(
            name=node.name,
            kind=kind,
            start_line=node.lineno,
            end_line=end_line,
            signature=signature,
            docstring=ast.get_docstring(node),
            methods=[],
        )

from pathlib import Path

import pytest

from prpilot.context.indexer import PythonSymbolIndexer
from prpilot.context.models import SearchResult, Symbol
from prpilot.context.packer import ContextPacker
from prpilot.context.scanner import RepositoryScanner


@pytest.fixture
def sample_workspace(tmp_path: Path):
    # Create some mock files
    file1 = tmp_path / "main.py"
    file1.write_text("def hello():\n    return 'world'\n", encoding="utf-8")

    file2 = tmp_path / "models.py"
    file2.write_text(
        "class User:\n    def __init__(self, name):\n        self.name = name\n", encoding="utf-8"
    )

    # Hidden git folder
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "config").write_text("secret", encoding="utf-8")

    return tmp_path


def test_repository_scanner_list_files(sample_workspace: Path):
    scanner = RepositoryScanner(sample_workspace)
    files = scanner.list_files()
    assert "main.py" in files
    assert "models.py" in files
    assert ".git/config" not in files


def test_repository_scanner_search(sample_workspace: Path):
    scanner = RepositoryScanner(sample_workspace)
    results = scanner.search("hello")
    assert len(results) == 1
    assert results[0].file_path == "main.py"
    assert results[0].line_number == 1
    assert "hello()" in results[0].content


def test_python_symbol_indexer(sample_workspace: Path):
    indexer = PythonSymbolIndexer(sample_workspace)
    symbol_map = indexer.index_directory()

    assert "main.py" in symbol_map
    assert len(symbol_map["main.py"]) == 1
    assert symbol_map["main.py"][0].name == "hello"
    assert symbol_map["main.py"][0].kind == "function"

    assert "models.py" in symbol_map
    assert len(symbol_map["models.py"]) == 1
    assert symbol_map["models.py"][0].name == "User"
    assert symbol_map["models.py"][0].kind == "class"
    assert len(symbol_map["models.py"][0].methods) == 1
    assert symbol_map["models.py"][0].methods[0].name == "__init__"


def test_context_packer():
    packer = ContextPacker()

    tree = ["main.py", "models.py"]
    symbols = {
        "main.py": [
            Symbol(name="hello", kind="function", start_line=1, end_line=2, signature="def hello()")
        ]
    }
    snippets = [SearchResult(file_path="main.py", line_number=1, content="def hello():")]

    packed = packer.pack(tree, symbols, snippets, max_tokens=1000)

    assert "<snippets>" in packed.content
    assert "def hello():" in packed.content
    assert "<symbols>" in packed.content
    assert "def hello()" in packed.content
    assert "<tree>" in packed.content
    assert "models.py" in packed.content


def test_context_packer_budget():
    packer = ContextPacker(chars_per_token_estimate=1.0)

    tree = ["long_file_name_1.py", "long_file_name_2.py"]
    packed = packer.pack(tree, {}, [], max_tokens=20)  # Very small budget

    # Should drop the tree entirely
    assert "<tree>" not in packed.content

    # Give it enough budget to hold the xml tags and part of the tree
    packed2 = packer.pack(tree, {}, [], max_tokens=60)
    assert "(truncated)" in packed2.content

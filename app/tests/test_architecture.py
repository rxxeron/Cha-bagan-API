"""Architecture boundary tests (Section 19 Hexagonal Architecture).

Verifies via Python AST parsing that EVERY `.py` file under `app/core/`
imports ONLY Python standard library modules or `app.core.*`.
Any external package (FastAPI, Pydantic, SQLAlchemy, PyYAML, httpx, etc.)
or outer-layer import (`app.adapters`, `app.api`, `app.ui`) fails the suite.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import List, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CORE_DIR = REPO_ROOT / "app" / "core"

STDLIB_MODULES: Set[str] = set(sys.stdlib_module_names) | {"__future__"}


def _collect_imports(py_file: Path) -> List[Tuple[int, str]]:
    """Return list of (lineno, imported_module_name) for a Python source file."""
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    imports: List[Tuple[int, str]] = []

    rel_parts = py_file.relative_to(REPO_ROOT).with_suffix("").parts
    pkg_parts = rel_parts[:-1] if rel_parts[-1] != "__init__" else rel_parts[:-1]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                up = node.level - 1
                if up >= len(pkg_parts):
                    resolved = node.module or "<relative-escape>"
                else:
                    base = pkg_parts[: len(pkg_parts) - up]
                    resolved = ".".join((*base, node.module)) if node.module else ".".join(base)
                imports.append((node.lineno, resolved))
                continue
            if node.module:
                imports.append((node.lineno, node.module))
    return imports


def _is_allowed_core_import(module_name: str) -> bool:
    if module_name == "app.core" or module_name.startswith("app.core."):
        return True
    top_level = module_name.split(".", 1)[0]
    return top_level in STDLIB_MODULES


def test_core_directory_exists_and_has_python_modules() -> None:
    assert CORE_DIR.is_dir(), f"Expected core directory at {CORE_DIR}"
    py_files = sorted(CORE_DIR.rglob("*.py"))
    assert len(py_files) >= 5, f"Expected core domain modules in {CORE_DIR}, found {len(py_files)}"


def test_core_imports_only_stdlib_or_app_core() -> None:
    """Every .py file under app/core/ must import ONLY stdlib or app.core.*."""
    violations: List[str] = []

    for py_file in sorted(CORE_DIR.rglob("*.py")):
        rel = py_file.relative_to(REPO_ROOT)
        for lineno, mod in _collect_imports(py_file):
            if not _is_allowed_core_import(mod):
                violations.append(f"{rel}:{lineno} imports disallowed module '{mod}'")

    assert not violations, (
        "Hexagonal boundary violation(s) in app/core/:\n" + "\n".join(violations)
    )

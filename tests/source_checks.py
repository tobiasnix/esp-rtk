# SPDX-License-Identifier: AGPL-3.0-only
"""AST helpers for source checks (forbidden or required calls, imports, literals).

Checks run on the syntax tree, never on the raw text, so comments and
docstrings may mention a forbidden name. Not a test module itself (no
test_ prefix); test modules import it with `from source_checks import ...`.
"""
import ast
import inspect
import os
import textwrap


def source_tree(obj):
    """Parse the source of a module, class or function into an AST."""
    return ast.parse(textwrap.dedent(inspect.getsource(obj)))


def called_names(tree):
    """Names of all called objects: `f()` gives "f", `a.f()` gives "f" and "a.f"."""
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            names.add(func.id)
        elif isinstance(func, ast.Attribute):
            names.add(func.attr)
            if isinstance(func.value, ast.Name):
                names.add("%s.%s" % (func.value.id, func.attr))
    return names


def imported_modules(tree):
    """Module names from `import x` and `from x import y` statements."""
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def string_constants(tree):
    """All string literals in source order of the walk (docstrings included)."""
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)]


def production_packages(repo):
    """Sorted names of the directories in the repository root that hold an __init__.py."""
    return sorted(name for name in os.listdir(repo)
                  if os.path.isfile(os.path.join(repo, name, "__init__.py")))


def has_internal_sources(repo):
    """Recognize the development tree even when a single private path is missing."""
    return (os.path.isdir(os.path.join(repo, "docs", "internal"))
            or os.path.isfile(os.path.join(repo, "tools", "public_manifest.txt")))


def repository_files(repo):
    """Read Git's index, or enumerate source archives without local capture trees."""
    import subprocess
    if os.path.exists(os.path.join(repo, ".git")):
        result = subprocess.run(["git", "ls-files", "-z"], cwd=repo,
                                capture_output=True, check=True)
        return result.stdout.decode("utf-8").rstrip("\0").split("\0") if result.stdout else []
    # Public release archives have no index. Ignore local state if contributors
    # have already run tools beside an extracted copy.
    excluded = {".git", "backup", "artifacts", ".worktrees", ".superpowers",
                ".claude", "__pycache__", "test-results", "node_modules", ".venv"}
    paths = []
    for folder, directories, names in os.walk(repo):
        directories[:] = sorted(name for name in directories if name not in excluded)
        paths.extend(os.path.relpath(os.path.join(folder, name), repo).replace(os.sep, "/")
                     for name in sorted(names))
    return sorted(paths)

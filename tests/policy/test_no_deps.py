import ast
from pathlib import Path

POLICY_DIR = Path(__file__).resolve().parents[2] / "app" / "policy"

FORBIDDEN_MODULES = {
    "httpx", "requests", "urllib", "sqlalchemy", "sqlite3", "openai",
    "app.tms", "app.agent", "app.workflow", "app.db", "app.models",
    "app.config", "app.main", "fastapi",
}


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


def test_policy_imports_are_stdlib_or_policy_only():
    files = sorted(POLICY_DIR.glob("*.py"))
    assert files
    for path in files:
        for name in _imports(path):
            assert not any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN_MODULES), (
                path.name, name
            )
            assert name.startswith("app.policy") or name.split(".")[0] in {
                "__future__", "re", "json", "datetime", "zoneinfo", "pathlib", "typing",
            }, (path.name, name)

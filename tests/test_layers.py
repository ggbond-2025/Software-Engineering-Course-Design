"""保护设备、控制与策略的依赖方向，以及持久化边界。"""

import ast
import unittest

from backend.core.database import ROOT


class LayerTests(unittest.TestCase):
    def test_dependencies_and_queries(self):
        for folder in ("backend/api", "backend/services", "backend/models", "backend/core", "gateway"):
            for path in (ROOT / folder).glob("*.py"):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    location = f"{path.name}:{getattr(node, 'lineno', 0)}"
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                        if folder in ("backend/api", "backend/services"):
                            self.assertNotIn(node.func.attr, ("execute", "executemany", "executescript"), location)
                        if folder == "backend/api":
                            self.assertNotEqual(node.func.attr, "dispatch", location)
                    if not isinstance(node, (ast.Import, ast.ImportFrom)):
                        continue
                    prefix = node.module + "." if isinstance(node, ast.ImportFrom) and node.module else ""
                    for alias in node.names:
                        dependency = prefix + alias.name
                        if folder != "backend/api":
                            self.assertFalse(dependency.startswith("backend.api."), location)
                        if folder in ("gateway", "backend/models", "backend/core") or path.name == "control.py":
                            self.assertFalse(dependency.startswith("backend.services."), location)
                        if path.name == "policy.py":
                            self.assertFalse(dependency.startswith(("sqlite3", "backend.core.database")), location)

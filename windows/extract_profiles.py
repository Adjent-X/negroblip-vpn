"""Regenerate windows/service/profiles.py from the Linux helper so both builds parse profiles the same way."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "windows" / "service" / "profiles.py"


def main():
    current = TARGET.read_text(encoding="utf-8")
    end = current.index(")", current.index("HOOKS = (")) + 1
    header = current[:end] + "\n\n"
    old = ast.parse(current)
    wanted = []
    for node in old.body:
        if isinstance(node, ast.FunctionDef):
            wanted.append(node.name)
        elif isinstance(node, ast.Assign) and node.targets[0].id != "HOOKS":
            wanted.append(node.targets[0].id)
    source = (ROOT / "helper" / "negroblip-helper").read_text(encoding="utf-8")
    found = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef):
            found[node.name] = node
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            found[node.targets[0].id] = node
    body = "\n\n\n".join(ast.get_source_segment(source, found[name]) for name in wanted)
    TARGET.write_text(header + body + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

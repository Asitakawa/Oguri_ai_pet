"""Worker process for user-provided skills.

The parent process sends one JSON object on stdin. The worker imports only the
requested script, calls ``execute`` with the supplied arguments, and returns a
JSON result on stdout.
"""
from __future__ import annotations

import importlib.util
import json
import sys


def run(script_path: str, arguments: dict) -> int:
    try:
        spec = importlib.util.spec_from_file_location("oguri_external_skill", script_path)
        if spec is None or spec.loader is None:
            raise RuntimeError("无法加载技能脚本")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        execute = getattr(module, "execute", None)
        if not callable(execute):
            raise RuntimeError("技能缺少 execute 函数")
        result = execute(**arguments)
        print(json.dumps({"ok": True, "result": "" if result is None else str(result)},
                         ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


def main() -> int:
    if len(sys.argv) != 2:
        print(json.dumps({"ok": False, "error": "缺少技能路径"}, ensure_ascii=False))
        return 2
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(json.dumps({"ok": False, "error": f"参数无效: {exc}"}, ensure_ascii=False))
        return 2
    return run(sys.argv[1], payload if isinstance(payload, dict) else {})


if __name__ == "__main__":
    raise SystemExit(main())

"""技能管理器"""
from __future__ import annotations

import ast
import inspect
import json
import os
import posixpath
import shutil
import threading
import zipfile

from core.paths import get_data_path, get_resource_path
from core.skill_system.loader import load_scripts, parse_frontmatter, parse_parameters
from utils.logger import get_logger
from utils.persistence import atomic_write_json

log = get_logger("skill_manager")

SKILLS_DIR = get_resource_path("skills")
CONFIG_PATH = get_data_path("skills_config.json")

_TYPE_MAP = {int: "integer", float: "number", bool: "boolean", str: "string"}
_MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
_MAX_ARCHIVE_FILES = 100


class SkillManager:
    def __init__(self, pet) -> None:
        self.pet = pet
        self._lock = threading.Lock()
        self._skills = {}
        self._config = self._load_config()
        self._load_all()

    def _load_config(self):
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_config(self):
        try:
            atomic_write_json(CONFIG_PATH, self._config)
        except IOError as e:
            log.warning("技能配置保存失败: %s", e)

    def _load_all(self):
        with self._lock:
            self._skills.clear()
        if not os.path.isdir(SKILLS_DIR):
            return
        for entry in sorted(os.listdir(SKILLS_DIR)):
            skill_dir = os.path.join(SKILLS_DIR, entry)
            md_path = os.path.join(skill_dir, "SKILL.md")
            if os.path.isdir(skill_dir) and os.path.isfile(md_path):
                self._load_one(entry, skill_dir, md_path)

    def _load_one(self, dirname, skill_dir, md_path):
        try:
            with open(md_path, "r", encoding="utf-8") as f:
                raw = f.read()
        except IOError:
            return
        fm, body = parse_frontmatter(raw)
        name = fm.get("name") or dirname
        desc = fm.get("description", "")
        params = parse_parameters(fm, body)
        execute_fn = load_scripts(skill_dir, f"skill_{name}")
        with self._lock:
            if name in self._skills:
                log.warning("跳过技能 %s（目录 %s）：与已有技能重名", name, dirname)
                return
        if execute_fn is None:
            log.warning("跳过技能 %s（目录 %s）：缺少可执行的 execute 实现", name, dirname)
            return
        with self._lock:
            self._skills[name] = {
                "name": name,
                "description": desc,
                "parameters": params,
                "execute_fn": execute_fn,
                "dirname": dirname,
            }

    def is_enabled(self, name):
        with self._lock:
            return self._config.get(name, True)

    def toggle(self, name, enabled):
        with self._lock:
            self._config[name] = enabled
        self._save_config()

    def get_tools(self):
        tools = []
        with self._lock:
            items = list(self._skills.items())
        for name, sk in items:
            if not sk["execute_fn"] or not self._config.get(name, True):
                continue
            props = {}
            required = []
            for p in sk["parameters"]:
                props[p["name"]] = {
                    "type": _TYPE_MAP.get(p.get("type", str), "string"),
                    "description": p.get("description", ""),
                }
                if p.get("required"):
                    required.append(p["name"])
            tools.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": sk["description"],
                    "parameters": {
                        "type": "object",
                        "properties": props,
                        "required": required,
                    },
                },
            })
        return tools

    def execute(self, name, arguments: str = "{}"):
        with self._lock:
            if name not in self._skills:
                return f"未知技能: {name}"
            sk = self._skills[name]
        if not sk["execute_fn"]:
            return f"技能 {name} 没有后端实现"
        try:
            kwargs = json.loads(arguments) if isinstance(arguments, str) else arguments
            sig = inspect.signature(sk["execute_fn"])
            filtered = {k: v for k, v in kwargs.items() if k in sig.parameters}
            if "_pet" in sig.parameters:
                filtered["_pet"] = self.pet
            result = sk["execute_fn"](**filtered)
            return str(result) if result is not None else ""
        except Exception as e:
            log.exception("技能执行错误: %s", e)
            return f"技能执行错误: {e}"

    def list_skills(self):
        with self._lock:
            return [
                {"name": s["name"], "description": s["description"],
                 "enabled": self._config.get(s["name"], True),
                 "dirname": s.get("dirname", "")}
                for s in self._skills.values()
            ]

    def get_skill_detail(self, name):
        with self._lock:
            sk = self._skills.get(name)
            if not sk:
                return None
            return {
                "name": sk["name"],
                "description": sk["description"],
                "enabled": self._config.get(name, True),
                "dirname": sk["dirname"],
                "parameters": sk["parameters"],
            }

    def remove_skill(self, name):
        with self._lock:
            if name not in self._skills:
                return False
            d = self._skills[name]["dirname"]
            path = os.path.join(SKILLS_DIR, d)
        try:
            shutil.rmtree(path)
            with self._lock:
                self._skills.pop(name, None)
                self._config.pop(name, None)
            self._save_config()
            return True
        except OSError as e:
            log.warning("删除技能失败: %s", e)
            return False

    def add_skill_zip(self, zip_path):
        if not os.path.isfile(zip_path) or not zip_path.endswith(".zip"):
            return False, "仅支持 .zip 文件"
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                members = zf.namelist()
                if not members:
                    return False, "压缩包为空"
                if len(members) > _MAX_ARCHIVE_FILES:
                    return False, "压缩包文件数量过多"
                if sum(info.file_size for info in zf.infolist()) > _MAX_ARCHIVE_BYTES:
                    return False, "压缩包解压后过大"
                # Validate every member before extraction. ``extractall`` can
                # otherwise be used by a crafted archive to write outside the
                # skills directory.
                clean_members = []
                for info in zf.infolist():
                    name = info.filename.replace("\\", "/").rstrip("/")
                    normalized = posixpath.normpath(name)
                    if (not name or name.startswith("/") or name.startswith("../")
                            or "/../" in f"/{name}/" or normalized != name):
                        return False, "压缩包包含非法路径"
                    mode = (info.external_attr >> 16) & 0o170000
                    if mode == 0o120000:
                        return False, "压缩包不允许包含符号链接"
                    clean_members.append(name)
                top = clean_members[0].split("/")[0]
                if not top or any(name.split("/")[0] != top for name in clean_members):
                    return False, "压缩包必须只包含一个技能目录"
                md_path = f"{top}/SKILL.md"
                if md_path not in clean_members:
                    return False, "压缩包内未找到 SKILL.md"
                target_dir = os.path.join(SKILLS_DIR, top)
                if os.path.exists(target_dir):
                    return False, f"技能 {top} 已存在"
                zf.extractall(SKILLS_DIR)
            self._load_all()
            return True, f"技能 {top} 添加成功"
        except (zipfile.BadZipFile, OSError) as e:
            return False, f"解压失败: {e}"

    def add_skill(self, source_path):
        if not os.path.isfile(source_path) or not source_path.endswith(".py"):
            return False, "仅支持 .py 文件"
        base = os.path.splitext(os.path.basename(source_path))[0]
        target_dir = os.path.join(SKILLS_DIR, base)
        if os.path.exists(target_dir):
            return False, f"技能 {base} 已存在"
        try:
            os.makedirs(os.path.join(target_dir, "scripts"), exist_ok=True)
            shutil.copy2(source_path, os.path.join(target_dir, "scripts", "helper.py"))
            name_hint = os.path.splitext(os.path.basename(source_path))[0]

            param_rows = ""
            skill_name = name_hint
            skill_desc = "外部导入的技能"
            try:
                # Read metadata from the syntax tree. Importing an untrusted
                # skill merely to inspect its signature would execute its
                # module-level code before the user has confirmed anything.
                with open(source_path, "r", encoding="utf-8") as handle:
                    tree = ast.parse(handle.read(), source_path)
                literals = {}
                execute_node = None
                for node in tree.body:
                    if isinstance(node, ast.Assign) and len(node.targets) == 1:
                        target = node.targets[0]
                        if isinstance(target, ast.Name) and target.id in {"NAME", "DESCRIPTION"}:
                            try:
                                literals[target.id] = ast.literal_eval(node.value)
                            except (ValueError, TypeError, SyntaxError):
                                pass
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "execute":
                        execute_node = node
                skill_name = str(literals.get("NAME") or name_hint)
                skill_desc = str(literals.get("DESCRIPTION") or "外部导入的技能")
                if execute_node:
                    args = execute_node.args
                    missing = object()
                    defaults = [missing] * (len(args.args) - len(args.defaults)) + list(args.defaults)
                    for arg, default in zip(args.args, defaults):
                        if arg.arg == "_pet":
                            continue
                        ptype = "string"
                        if isinstance(arg.annotation, ast.Name):
                            ptype = {"int": "integer", "float": "number", "bool": "boolean"}.get(
                                arg.annotation.id, "string"
                            )
                        preq = "是" if default is missing else "否"
                        param_rows += f"| {arg.arg} | {ptype} | {preq} | {arg.arg} |\n"
            except (OSError, SyntaxError, UnicodeError):
                param_rows = ""
            if not param_rows:
                param_rows = "| input | string | 否 | 输入内容 |\n"

            sk_md = f"""---
name: {skill_name}
description: {skill_desc}
---

# {name_hint}

## Parameters

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
{param_rows}"""
            with open(os.path.join(target_dir, "SKILL.md"), "w", encoding="utf-8") as f:
                f.write(sk_md)
            self._load_all()
            return True, f"技能 {name_hint} 添加成功"
        except OSError as e:
            return False, f"添加失败: {e}"

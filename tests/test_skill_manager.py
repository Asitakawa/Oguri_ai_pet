"""技能管理器：重名/缺 execute 防御 + tools/执行路由"""
import json
import os
import zipfile

from core.skill_system.manager import SkillManager


class DummyPet:
    pass


def _make_skill(dirpath, name, desc, exec_body):
    d = dirpath / name
    (d / "scripts").mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"""---
name: {name}
description: {desc}
---

## Parameters

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| x | string | 否 | 参数 |
""",
        encoding="utf-8",
    )
    (d / "scripts" / "helper.py").write_text(exec_body, encoding="utf-8")


def test_manager_skips_duplicate_and_noexec(tmp_path, monkeypatch):
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(tmp_path))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))

    _make_skill(tmp_path, "good", "好技能", "def execute(x='a'):\n    return f'ok-{x}'\n")
    # 重名技能：目录名 zdup（排在 good 之后加载），SKILL.md 声明 name: good，应被跳过
    zd = tmp_path / "zdup"
    (zd / "scripts").mkdir(parents=True, exist_ok=True)
    (zd / "SKILL.md").write_text(
        "---\nname: good\ndescription: 重名技能\n---\n\n## Parameters\n\n"
        "| 参数 | 类型 | 必填 | 说明 |\n|------|------|------|------|\n"
        "| x | string | 否 | 参数 |\n",
        encoding="utf-8",
    )
    (zd / "scripts" / "helper.py").write_text(
        "def execute():\n    return 'dup'\n", encoding="utf-8"
    )
    # 无 execute 实现，应被跳过
    _make_skill(tmp_path, "noexec", "无实现", "x = 1\n")

    m = SkillManager(DummyPet())
    names = [s["name"] for s in m.list_skills()]
    assert names == ["good"], names

    tools = m.get_tools()
    assert len(tools) == 1
    assert tools[0]["function"]["name"] == "good"
    assert tools[0]["function"]["parameters"]["properties"]["x"]["type"] == "string"

    assert m.execute("good", '{"x": "b"}') == "ok-b"
    assert m.execute("unknown") == "未知技能: unknown"


def test_manager_toggle_persists(tmp_path, monkeypatch):
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(tmp_path))
    cfg_path = tmp_path / "cfg.json"
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(cfg_path))

    _make_skill(tmp_path, "good", "好技能", "def execute():\n    return 'ok'\n")
    m = SkillManager(DummyPet())
    assert m.is_enabled("good") is True
    m.toggle("good", False)
    assert m.is_enabled("good") is False
    assert json.loads(cfg_path.read_text(encoding="utf-8")) == {"good": False}
    assert m.get_tools() == []
    assert m.execute("good") == "技能已停用: good"


def test_execute_error_returns_message(tmp_path, monkeypatch):
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(tmp_path))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))
    _make_skill(tmp_path, "boom", "会炸", "def execute():\n    raise ValueError('boom')\n")
    m = SkillManager(DummyPet())
    result = m.execute("boom")
    assert "boom" in result


def test_execute_rejects_missing_required_parameters(tmp_path, monkeypatch):
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(tmp_path))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))
    d = tmp_path / "required"
    (d / "scripts").mkdir(parents=True)
    (d / "SKILL.md").write_text(
        "---\nname: required\ndescription: 必填\n---\n\n"
        "| 参数 | 类型 | 必填 | 说明 |\n|---|---|---|---|\n"
        "| city | string | 是 | 城市 |\n",
        encoding="utf-8",
    )
    (d / "scripts" / "helper.py").write_text(
        "def execute(city):\n    return city\n", encoding="utf-8"
    )
    manager = SkillManager(DummyPet())
    assert manager.execute("required", "{}") == "技能缺少必填参数: city"
    assert manager.execute("required", '{"city":"深圳"}') == "深圳"


def test_declared_parameter_types_are_normalized_and_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(tmp_path))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))
    d = tmp_path / "typed"
    (d / "scripts").mkdir(parents=True)
    (d / "SKILL.md").write_text(
        "---\nname: typed\ndescription: 类型\n---\n\n"
        "| 参数 | 类型 | 必填 | 说明 |\n|---|---|---|---|\n"
        "| count | integer | 是 | 次数 |\n| enabled | boolean | 是 | 开关 |\n",
        encoding="utf-8",
    )
    (d / "scripts" / "helper.py").write_text(
        "def execute(count, enabled):\n    return f'{count}:{enabled}:{type(count).__name__}'\n",
        encoding="utf-8",
    )
    manager = SkillManager(DummyPet())
    assert manager.execute("typed", '{"count":"3","enabled":"是"}') == "3:True:int"
    assert "类型错误" in manager.execute("typed", '{"count":"3.5","enabled":true}')


def test_restricted_skill_requires_approval(tmp_path, monkeypatch):
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(tmp_path))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))
    d = tmp_path / "sensitive"
    (d / "scripts").mkdir(parents=True)
    (d / "SKILL.md").write_text(
        "---\nname: sensitive\ndescription: 敏感\npermission: sensitive\n---\n",
        encoding="utf-8",
    )
    (d / "scripts" / "helper.py").write_text("def execute():\n    return 'ok'\n", encoding="utf-8")
    manager = SkillManager(DummyPet())
    assert manager.execute("sensitive") == "技能需要确认后才能执行: sensitive"
    assert manager.execute("sensitive", approved=True) == "ok"


def test_zip_import_rejects_path_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(tmp_path / "skills"))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("good/SKILL.md", "---\nname: good\n---\n")
        zf.writestr("good/../escape.txt", "owned")
    result, message = SkillManager(DummyPet()).add_skill_zip(str(archive))
    assert result is False
    assert "非法路径" in message
    assert not (tmp_path / "escape.txt").exists()


def test_zip_import_requires_single_root_directory(tmp_path, monkeypatch):
    skills = tmp_path / "skills"
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(skills))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))
    archive = tmp_path / "two-roots.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("a/SKILL.md", "---\nname: a\n---\n")
        zf.writestr("b/extra.txt", "x")
    result, message = SkillManager(DummyPet()).add_skill_zip(str(archive))
    assert result is False
    assert "一个技能目录" in message


def test_zip_import_accepts_normal_skill_archive(tmp_path, monkeypatch):
    skills = tmp_path / "skills"
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(skills))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))
    archive = tmp_path / "good.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("good/", "")
        zf.writestr("good/SKILL.md", "---\nname: good\ndescription: test\n---\n")
        zf.writestr("good/scripts/helper.py", "def execute():\n    return 'ok'\n")
    result, message = SkillManager(DummyPet()).add_skill_zip(str(archive))
    assert result is True, message


def test_single_python_import_does_not_execute_module_during_metadata_scan(tmp_path, monkeypatch):
    skills = tmp_path / "skills"
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(skills))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))
    marker = tmp_path / "executed.txt"
    source = tmp_path / "safe.py"
    source.write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('bad')\n"
        "NAME = 'safe'\nDESCRIPTION = 'safe skill'\n"
        "def execute(city: str, _pet=None):\n    return city\n",
        encoding="utf-8",
    )
    manager = SkillManager(DummyPet())
    # Isolate the metadata scan from the intentional post-import skill load.
    manager._load_all = lambda: None
    result, message = manager.add_skill(str(source))
    assert result is True, message
    assert not marker.exists()


def test_user_skill_runs_in_worker_process(tmp_path, monkeypatch):
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    monkeypatch.setattr("core.skill_system.manager.SKILLS_DIR", str(builtin))
    monkeypatch.setattr("core.skill_system.manager.BUILTIN_SKILLS_DIR", str(builtin))
    monkeypatch.setattr("core.skill_system.manager.USER_SKILLS_DIR", str(user))
    monkeypatch.setattr("core.skill_system.manager.CONFIG_PATH", str(tmp_path / "cfg.json"))
    skill = user / "external"
    (skill / "scripts").mkdir(parents=True)
    marker = tmp_path / "worker.pid"
    (skill / "SKILL.md").write_text(
        "---\nname: external\ndescription: 外部\n---\n\n"
        "| 参数 | 类型 | 必填 | 说明 |\n|---|---|---|---|\n"
        "| city | string | 是 | 城市 |\n",
        encoding="utf-8",
    )
    (skill / "scripts" / "helper.py").write_text(
        "import os\n"
        f"from pathlib import Path\nPath({str(marker)!r}).write_text(str(os.getpid()))\n"
        "def execute(city):\n    return city\n",
        encoding="utf-8",
    )

    manager = SkillManager(DummyPet())
    assert manager.list_skills()[0]["isolated"] is True
    assert manager.execute("external", '{"city":"深圳"}') == "深圳"
    assert int(marker.read_text(encoding="utf-8")) != os.getpid()

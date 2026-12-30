from __future__ import annotations

import json

from utils.json_store import JsonStore


def test_missing_store_returns_fresh_defaults(tmp_path):
    store = JsonStore(str(tmp_path / "state.json"), dict)
    first = store.load()
    first["value"] = 1
    assert store.load() == {}


def test_invalid_json_is_quarantined(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{broken", encoding="utf-8")
    store = JsonStore(str(path), lambda: {"fresh": True})

    assert store.load() == {"fresh": True}
    assert not path.exists()
    backups = list(tmp_path.glob("state.json.corrupt.*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{broken"


def test_decoder_rejects_wrong_shape_and_save_is_atomic(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps([1, 2]), encoding="utf-8")
    store = JsonStore(str(path), lambda: {"items": []})

    def decode(value):
        if not isinstance(value, dict) or not isinstance(value.get("items"), list):
            raise ValueError("invalid shape")
        return value

    assert store.load(decode) == {"items": []}
    store.save({"items": ["ok"]})
    assert json.loads(path.read_text(encoding="utf-8")) == {"items": ["ok"]}
    assert not list(tmp_path.glob(".oguri-*.tmp"))


def test_remove_ignores_missing_file(tmp_path):
    store = JsonStore(str(tmp_path / "state.json"), dict)
    store.remove()
    store.save({"ok": True})
    store.remove()
    assert not (tmp_path / "state.json").exists()

from ui.live2d_host import _command_to_script
from ui.live2d_renderer import Live2DRenderer


def test_live2d_renderer_discovers_model3_file(tmp_path):
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    (model_dir / "sample.model3.json").write_text("{}", encoding="utf-8")

    renderer = Live2DRenderer(model_dir)

    assert renderer.available
    assert renderer.model_file.name == "sample.model3.json"


def test_live2d_command_script_is_json_safe():
    script = _command_to_script({"type": "talk", "text": "训练员说 \"你好\""})

    assert script.startswith("window.oguriLive2d")
    assert "训练员说" in script
    assert "你好" in script


def test_live2d_health_checks_referenced_assets_and_vendor(tmp_path, monkeypatch):
    model_dir = tmp_path / "model"
    vendor_dir = tmp_path / "vendor"
    model_dir.mkdir()
    vendor_dir.mkdir()
    (model_dir / "sample.model3.json").write_text(
        '{"FileReferences":{"Moc":"sample.moc3","Textures":["tex.png"],'
        '"Motions":{"Idle":[{"File":"idle.motion3.json"}]}}}',
        encoding="utf-8",
    )
    for name in ("sample.moc3", "tex.png", "idle.motion3.json"):
        (model_dir / name).write_bytes(b"x")
    for name in ("pixi.min.js", "live2d.min.js", "live2dcubismcore.min.js", "index.min.js"):
        (vendor_dir / name).write_text("", encoding="utf-8")
    monkeypatch.setenv("OGURI_LIVE2D_VENDOR_DIR", str(vendor_dir))

    report = Live2DRenderer(model_dir).health()

    assert report["healthy"] is True
    assert report["modelFound"] is True
    assert report["vendorFound"] is True
    assert report["missing"] == []


def test_live2d_health_reports_missing_references(tmp_path, monkeypatch):
    model_dir = tmp_path / "model"
    vendor_dir = tmp_path / "vendor"
    model_dir.mkdir()
    vendor_dir.mkdir()
    (model_dir / "sample.model3.json").write_text(
        '{"FileReferences":{"Moc":"missing.moc3"}}', encoding="utf-8"
    )
    monkeypatch.setenv("OGURI_LIVE2D_VENDOR_DIR", str(vendor_dir))

    report = Live2DRenderer(model_dir).health()

    assert report["healthy"] is False
    assert "missing.moc3" in report["missing"]

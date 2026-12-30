from __future__ import annotations

from PIL import Image

from tools.validate_sprite_sheet import main


def test_validate_sprite_sheet_tool_accepts_valid_sheet(tmp_path, capsys):
    path = tmp_path / "sprite.png"
    Image.new("RGBA", (48, 48), (1, 2, 3, 255)).save(path)
    assert main([str(path)]) == 0
    assert '"frameWidth": 16' in capsys.readouterr().out


def test_validate_sprite_sheet_tool_rejects_invalid_sheet(tmp_path, capsys):
    path = tmp_path / "sprite.png"
    Image.new("RGBA", (47, 48), (1, 2, 3, 255)).save(path)
    assert main([str(path)]) == 1
    assert "invalid sprite sheet" in capsys.readouterr().err

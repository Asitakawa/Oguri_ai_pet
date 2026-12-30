from __future__ import annotations

import pytest
from PIL import Image

from ui.pet_sprite import SHEET_ACTIONS, PetSprite


def test_split_sprite_sheet_maps_nine_frames():
    sheet = Image.new("RGBA", (90, 90), (0, 0, 0, 0))
    for index, name in enumerate(SHEET_ACTIONS):
        color = (index + 1, 0, 0, 255)
        cell = Image.new("RGBA", (30, 30), color)
        sheet.paste(cell, ((index % 3) * 30, (index // 3) * 30))

    frames = PetSprite.split_sprite_sheet(sheet)
    assert list(frames) == list(SHEET_ACTIONS)
    assert frames["error"].getpixel((1, 1)) == (9, 0, 0, 255)


def test_split_sprite_sheet_rejects_invalid_dimensions():
    with pytest.raises(ValueError, match="尺寸"):
        PetSprite.split_sprite_sheet(Image.new("RGBA", (91, 90)))


def test_set_image_reports_missing_action_without_touching_label():
    class Label:
        def __init__(self):
            self.calls = []

        def config(self, **kwargs):
            self.calls.append(kwargs)

    class Pet:
        def __init__(self):
            self.label = Label()

    sprite = PetSprite(Pet())
    sprite.images = {"stay": object()}
    assert sprite.set_image("think") is False
    assert sprite.pet.label.calls == []
    assert sprite.set_image("stay") is True
    assert len(sprite.pet.label.calls) == 1

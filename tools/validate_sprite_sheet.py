"""Validate a 3x3 desktop-pet sprite sheet before committing it.

Usage
-----
python tools/validate_sprite_sheet.py resources/images/sprite_sheet.png
"""
from __future__ import annotations

import argparse
import json
import sys

from PIL import Image

from ui.pet_sprite import PetSprite


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Validate Oguri Pet sprite_sheet.png")
    parser.add_argument("path")
    args = parser.parse_args(argv)
    try:
        with Image.open(args.path) as image:
            info = PetSprite.validate_sprite_sheet(image)
    except (OSError, ValueError) as exc:
        print(f"invalid sprite sheet: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

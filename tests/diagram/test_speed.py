# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The fast paths give the same bytes as the slow ones."""
import diagram_testkit  # noqa: F401  (engine on sys.path)
import pytest
from PIL import Image, ImageChops, ImageDraw


@pytest.mark.parametrize("size", [(300, 201), (61, 90), (40, 33)])
@pytest.mark.parametrize("r", [23.99, 16.0])
def test_round_png_matches_a_full_page_mask(tmp_path, size, r):
    import render
    w, h = size
    r = min(r, min(size) / 2 - 1)
    p = tmp_path / "page.png"
    Image.new("RGBA", size, (10, 120, 200, 255)).save(p)
    big = Image.new("L", (w * 4, h * 4), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * 4 - 1, h * 4 - 1), radius=r * 4, fill=255)
    render.round_png(p, r)
    diff = ImageChops.difference(Image.open(p).getchannel("A"), big.resize(size, Image.LANCZOS))
    assert diff.getbbox() is None


def test_font_subset_is_cut_once(tmp_path, monkeypatch):
    import fontset
    font = tmp_path / "f.ttf"
    font.write_bytes(b"source")
    cuts = []
    monkeypatch.setattr(fontset.style, "cache_dir", lambda *a: tmp_path)
    monkeypatch.setattr(fontset.fonts, "licence_class", lambda p: "modify")
    monkeypatch.setattr(fontset, "_make_subset", lambda *a: cuts.append(a) or b"cut")
    assert fontset._subset(font, "ab", 500, False) == fontset._subset(font, "ab", 500, False) == (b"cut", "truetype")
    assert len(cuts) == 1
    fontset._subset(font, "abc", 500, False)
    font.write_bytes(b"changed")
    fontset._subset(font, "ab", 500, False)
    assert len(cuts) == 3


def test_faces_of_one_file_share_one_instance(tmp_path, monkeypatch):
    import fontset
    import ltcore.fonts
    from fontTools.varLib import instancer
    font = ltcore.fonts.FONTS_DIR / "noto-sans-mono" / "NotoSansMono-Variable.ttf"
    cuts, real = [], instancer.instantiateVariableFont
    monkeypatch.setattr(fontset.style, "cache_dir", lambda *a: tmp_path)
    monkeypatch.setattr(instancer, "instantiateVariableFont", lambda f, loc: cuts.append(loc) or real(f, loc))
    fontset._instantiate.cache_clear()
    upright = fontset._cut(font, tmp_path, "X", 700, False)
    italic = fontset._cut(font, tmp_path, "X", 700, True)
    fontset._instantiate.cache_clear()                 # another process reads the cut from the cache folder
    assert fontset._make_subset(font, "ab", 700, False)
    assert len(cuts) == 1
    assert upright.read_bytes() != italic.read_bytes()

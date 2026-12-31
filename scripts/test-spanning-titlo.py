"""Exercise the built Monomakh desktop fonts with HarfBuzz and, if available, Core Text."""

from functools import lru_cache
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from typing import NamedTuple
import unicodedata

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.pointInsidePen import PointInsidePen
from fontTools.ttLib import TTFont


ROOT = Path(__file__).resolve().parents[1]
LEFT, MIDDLE, RIGHT = "\ufe2e", "\ufe26", "\ufe2f"


def span(letters):
    pieces = LEFT + MIDDLE * (len(letters) - 2) + RIGHT
    return "".join(base + piece for base, piece in zip(letters, pieces))


def shape(path, shaper, words, features=""):
    command = [
        "hb-shape", "--shapers=" + shaper, "--script=Cyrl", "--language=cu",
        "--direction=ltr", "--font-size=upem", "--features=" + features,
        "--no-glyph-names", "-O", "json", path,
    ]
    lines = subprocess.check_output(
        command, input="\n".join(words) + "\n", encoding="utf-8"
    ).splitlines()
    assert len(lines) == len(words)
    return map(json.loads, lines)


class Ink(NamedTuple):
    name: str
    left: float
    bottom: float
    right: float
    top: float
    dy: int


def check_font(path, shapers):
    font = TTFont(path)
    cmap = font.getBestCmap()
    glyphs = font.getGlyphSet()
    classes = font["GDEF"].table.GlyphClassDef.classDefs
    pieces = {cmap[ord(c)] for c in (LEFT, MIDDLE, RIGHT)}
    letters = [chr(cp) for cp in cmap if chr(cp).isalpha()
               and "CYRILLIC" in unicodedata.name(chr(cp), "")]
    assert set("іабгдмрсхъѠѸ") <= set(letters)
    pairs = [span(pair) for pair in product(letters, repeat=2)]
    longer = [span(("і", c, "і")) for c in letters]
    longer += [span("двдъ"), span("црь"), span("ѣіШіЁіі"), span("і" * 20 + "Ѣ" + "і" * 20)]
    accented = [
        span(("і҆", "с")), span(("І҆", "С")), span(("ѻ҆́", "т")),
        span(("н", "б", "с", "а̀")), span(("с", "т", "и́", "т")),
        span(("а̑", "б")), span(("а҅", "б")), span(("Ѿ́", "а")),
        span(("ї", "с")), span(("Ѡ", "а҆̀", "Ѹ")), span(("а҆", "и́")),
    ]
    # Synthetic probes for the accent classes: stress, kamora, either
    # breathing and the four breathing + stress combinations.
    vowels = "аеєиіоуъыьэюяѡѣѥѧѩѫѭѵѹѻꙋꙍꙑꙗ"
    accents = ("\u0301", "\u0300", "\u0311", "\u0485", "\u0486",
               "\u0485\u0301", "\u0485\u0300", "\u0486\u0301", "\u0486\u0300")
    for vowel, accent in product(vowels + vowels.upper(), accents):
        cluster = vowel + accent
        accented.extend([span((cluster, "а")), span(("і", cluster, "і")), span(("а", cluster))])
    controls = [
        "б҃", "а" + MIDDLE, "х" + LEFT, "ъ" + RIGHT,
        "а" + LEFT + "б" + MIDDLE, "а" + MIDDLE + "б" + RIGHT,
        "а" + LEFT + " б" + RIGHT, "а" + LEFT + "бв" + RIGHT,
        span(("а҃", "б")), span(("аⷢ҇", "б")), span(("Ѿ҆", "а")), span("ab"),
    ]

    @lru_cache(None)
    def bounds(name):
        pen = BoundsPen(glyphs)
        glyphs[name].draw(pen)
        return pen.bounds

    @lru_cache(None)
    def solid(name, height):
        # Check a line of ink inside each outline, not just intersecting boxes.
        left, _, right, _ = bounds(name)
        for x in range(round(left) + 4, round(right) - 3, 8):
            pen = PointInsidePen(glyphs, (x, height))
            glyphs[name].draw(pen)
            if not pen.getResult():
                return False
        return True

    def check_span(word, row):
        x = 0
        bars, bases, tops = [], [], []
        for g in row:
            assert g["g"], word
            name = font.getGlyphName(g["g"])
            x0, y0, x1, y1 = bounds(name)
            origin = x + g["dx"]
            dy = g["dy"]
            if name.split(".")[0] in pieces:
                assert classes.get(name) == 3 and glyphs[name].width == 0, word
                bars.append(Ink(name, origin + x0, dy + y0, origin + x1, dy + y1, dy))
            else:
                tops.append(dy + y1)  # Also clear any intervening accent.
                if classes.get(name) != 3:
                    bases.append(origin)
            # Core Text may distribute the cluster advance across several glyphs.
            x += g["ax"]
        assert len(bars) == len(bases) == 2 + word.count(MIDDLE), word
        assert bases[0] < bars[0].left < bases[1], word
        assert bases[-1] < bars[-1].right < x, word
        assert min(b.bottom for b in bars) > max(tops), word
        assert max(b.top for b in bars) <= font["OS/2"].usWinAscent, word
        assert all(a.right - b.left >= 16 for a, b in zip(bars, bars[1:])), word
        bottom, top = max(b.bottom for b in bars), min(b.top for b in bars)
        assert top - bottom >= 30, word
        assert all(solid(b.name, (top + bottom) // 2 - b.dy) for b in bars), word

    words = pairs + longer + accented
    for shaper in shapers:
        for features in ("salt=0", "salt=1"):
            for word, row in zip(words, shape(path, shaper, words, features)):
                if word == span("ѠѸ"):  # Verify the engine actually applied salt.
                    for c, g in zip("ѠѸ", row[::2]):
                        assert (font.getGlyphName(g["g"]) != cmap[ord(c)]) == (features == "salt=1")
                check_span(word, row)
            print(path.name, shaper, features, len(pairs), "pairs,", len(longer), "longer spans,",
                  len(accented), "accented spans passed")

        for word, row in zip(controls, shape(path, shaper, controls)):
            assert all(g["g"] for g in row), word
            names = [font.getGlyphName(g["g"]) for g in row]
            for c in (LEFT, MIDDLE, RIGHT, "҃"):
                assert names.count(cmap[ord(c)]) == word.count(c), word

        # Two spans in one run must choose heights independently.
        short, tall = span("хъ"), span("ѠЁ")
        for a, b in ((short, tall), (tall, short)):
            rows = shape(path, shaper, [a, b, a + b, "д" + a])
            marks = [[(g["g"], g["dy"]) for g in row
                      if classes.get(font.getGlyphName(g["g"])) == 3] for row in rows]
            assert marks[0] + marks[1] == marks[2] and marks[0] == marks[3], a + b
        for feature, text in [("ss06", "іі"), ("ss07", "іі"), ("ss08", "Зз"), ("ss09", "Чч"),
                              ("ss10", "Щщ"), ("ss11", "ыꙑ"), ("ss13", "хѣ")]:
            word = span(text)
            check_span(word, next(shape(path, shaper, [word], feature)))
        print(path.name, shaper, "controls, boundaries and stylistic sets passed")
    font.close()


if __name__ == "__main__":
    available = subprocess.check_output(["hb-shape", "--list-shapers"], text=True).split()
    shapers = ["ot"] + (["coretext"] if "coretext" in available else [])
    paths = [Path(arg) for arg in sys.argv[1:]] or [
        ROOT / "fonts" / fmt / f"Monomakh-Regular.{fmt}" for fmt in ("ttf", "otf")
    ]
    for path in paths:
        check_font(path, shapers)

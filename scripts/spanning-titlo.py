"""Regenerate Monomakh's spanning titlo glyphs, anchors and lookups in FontForge."""

from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import unicodedata

import fontforge


SOURCE = Path("sources/Monomakh-Regular.sfd")
LEFT, MIDDLE, RIGHT = PIECES = ("uniFE2E", "uniFE26", "uniFE2F")
HEIGHTS = (637, 875, 1080)  # Bottom of the 32-unit bar, in a 1000-unit em.
WIDTH_STEP = 64
# Vowels and historical vowel forms for which the intervening marks below
# clear the high bar. A breathing on e.g. Ѿ can extend above that bar.
VOWELS = "аеєиіоуъыьэюяѡѣѥѧѩѫѭѵѹѻꙋꙍꙑꙗ"


def collect_inputs(font):
    # Stress, kamora and breathings may intervene. A superscript letter,
    # pokrytie or ordinary titlo must still interrupt the pattern.
    stress = {"acutecomb", "gravecomb"}
    breathings = {"uni0485", "uni0486"}
    accents = stress | breathings | {"uni0311"}
    bases, vowels = set(), set()
    for glyph in font.glyphs():
        if glyph.unicode < 0:
            continue
        char = chr(glyph.unicode)
        if char.isalpha() and "CYRILLIC" in unicodedata.name(char, ""):
            bases.add(glyph.glyphname)
            if char in VOWELS + VOWELS.upper():
                vowels.add(glyph.glyphname)
    # Include the compound glyphs formed by ccmp, e.g. Ѿ + acute or a
    # breathing followed by stress, as well as salt and the stylistic sets.
    for glyph in font.glyphs():
        for _, kind, first, *rest in glyph.getPosSub("*"):
            if kind == "Ligature" and len(rest) == 1 and rest[0] in stress:
                if first in bases:
                    bases.add(glyph.glyphname)
                elif first in breathings:
                    accents.add(glyph.glyphname)
    for names in (bases, vowels, accents):
        todo = list(names)
        while todo:
            for _, kind, *targets in font[todo.pop()].getPosSub("*"):
                if kind in ("Substitution", "AltSubs"):
                    todo.extend(set(targets) - names)
                    names.update(targets)
    return bases, vowels, accents


def group_bases(font, bases):
    groups = defaultdict(list)
    for name in sorted(bases):
        glyph = font[name]
        width = (glyph.width + WIDTH_STEP - 1) // WIDTH_STEP * WIDTH_STEP
        # Allow for the 77-unit downstroke and at least 33 units of air.
        top = glyph.boundingBox()[3] + 110
        height = next((h for h in HEIGHTS if h >= top), None)
        if height is None:
            raise ValueError(f"No titlo height clears {name}")
        groups[width, height].append(name)
    return groups


def draw_bar(glyph, piece, width):
    # Overlap even under positive kerning. The pen is centred on the advance,
    # not on the (occasionally off-centre) anchor for a single Cyrillic mark.
    edge = width // 2 + 8
    pen = glyph.glyphPen()
    if piece == MIDDLE:
        pen.moveTo((-edge, 0))
        pen.lineTo((-edge, 32))
    else:
        # Original uniFE2E terminal, with a straight join instead of a round cap.
        x = -width // 4
        pen.moveTo((x + 124, 0))
        pen.curveTo((x + 120, 0), (x + 109, 2), (x + 106, 2))
        pen.curveTo((x + 96, 2), (x + 95, -26), (x + 95, -51))
        pen.curveTo((x + 95, -71), (x + 95, -77), (x + 78, -77))
        pen.curveTo((x + 63, -77), (x, -77), (x, -62))
        pen.curveTo((x, -43), (x, 15), (x + 3, 23))
        pen.curveTo((x + 5, 28), (x + 10, 32), (x + 17, 32))
    pen.lineTo((edge, 32))
    pen.lineTo((edge, 0))
    pen.closePath()


def new_mark(font, name):
    if name in font:
        glyph = font[name]
        glyph.clear()
    else:
        glyph = font.createChar(-1, name)
    glyph.glyphclass = "mark"
    glyph.width = 0
    return glyph


def add_marks(font, groups):
    scripts = (("DFLT", ("dflt",)), ("cyrl", ("dflt",)))
    font.addLookup("TitloPosition", "gpos_mark2base", (), (("mark", scripts),),
                   font.gpos_lookups[-1])
    font.addLookupSubtable("TitloPosition", "TitloPositionSub")
    font.addAnchorClass("TitloPositionSub", "SpanningTitlo")
    for group in groups.values():
        for name in group:
            font[name].addAnchorPoint("SpanningTitlo", "base", font[name].width // 2, 0)

    # The three heights share one set of outlines at each width.
    variants = {}
    for width, minimum in sorted(groups):
        if (width, minimum) in variants:
            continue
        for height in HEIGHTS:
            if height < minimum:
                continue
            names = [f"{piece}.titlo{width}h{height}" for piece in PIECES]
            variants[width, height] = names
            for i, name in enumerate(names):
                mark = new_mark(font, name)
                if height != minimum:
                    mark.addReference(variants[width, minimum][i])
                elif PIECES[i] == RIGHT:
                    mark.addReference(names[0], (-1, 0, 0, -1, 0, 32))
                else:
                    draw_bar(mark, PIECES[i], width)
                mark.width = 0
                mark.addAnchorPoint("SpanningTitlo", "mark", 0, -height)
    return variants


def glyph_class(names):
    return "[" + " ".join(names) + "]"


def add_substitutions(font, groups, variants, vowels, accents):
    # Validate from the right, then from the left, before fitting any piece.
    # A middle segment with a right end remains pending until a left end
    # reaches it. Restore any orphaned pending segments to ordinary macrons.
    active = [p + ".titloActive" for p in PIECES]
    pending = MIDDLE + ".titloPending"
    for outline, name in zip(variants[min(variants)], active):
        new_mark(font, name).addReference(outline)
    new_mark(font, pending).addReference(MIDDLE)

    bases = [name for group in groups.values() for name in group]
    lines = [
        "languagesystem DFLT dflt;", "languagesystem cyrl dflt;",
        f"@TitloBases = {glyph_class(bases)};",
        f"@TitloVowels = {glyph_class(sorted(vowels))};",
        f"@TitloAccents = {glyph_class(sorted(accents))};",
    ]
    order = []

    def substitution(name, old, new):
        lines.append(f"lookup {name} {{ sub {glyph_class(old)} by {glyph_class(new)}; }} {name};")

    def contextual(name, rules):
        lines.append(f"lookup {name} {{")
        lines.extend(rules)
        lines.append(f"}} {name};")
        order.append(name)

    left, middle, right = active
    contexts = ("@TitloBases", "@TitloVowels @TitloAccents")
    contextual("TitloFindEnd", [
        f"rsub {base} [{LEFT} {MIDDLE}]' {following} [{pending} {RIGHT}] by [{left} {pending}];"
        for base in contexts for following in contexts
    ])
    substitution("TitloActivate", [pending, RIGHT], [middle, right])
    contextual("TitloFindStart", [
        f"sub [{left} {middle}] {base} [{pending} {RIGHT}]' lookup TitloActivate;"
        for base in contexts
    ])
    substitution("TitloRestore", [pending], [MIDDLE])
    order.append("TitloRestore")

    # Each accented vowel uses its normal width but starts at the high tier.
    prefixes = defaultdict(list)
    for (width, height), group in sorted(groups.items()):
        prefixes[width, height].append(glyph_class(group))
        accented = sorted(vowels.intersection(group))
        if accented:
            prefixes[width, HEIGHTS[-1]].append(glyph_class(accented) + " @TitloAccents")
    rules = []
    for (width, height), contexts_for_size in prefixes.items():
        name = f"TitloFit{width}h{height}"
        substitution(name, active, variants[width, height])
        for prefix in contexts_for_size:
            rules.append(f"sub {prefix} {glyph_class(active)}' lookup {name};")
    contextual("TitloFit", rules)

    # Propagate the highest bar across the span, in both directions.
    backward, forward = [], []
    for height in reversed(HEIGHTS[1:]):
        low, raised, before, after = [], [], [], []
        for (width, h), names in variants.items():
            if h < height:
                low.extend(names)
                raised.extend(variants[width, height])
            if h == height:
                before.extend(names[:2])
                after.extend(names[1:])
        name = f"TitloRaise{height}"
        substitution(name, low, raised)
        # Only left and middle may look ahead; only middle and right may
        # look back. Adjacent titlos must never share a height.
        starts = [n for n in low if not n.startswith(RIGHT)]
        higher = [n for n in raised if not n.startswith(RIGHT)]
        ends = [n for n in low if not n.startswith(LEFT)]
        # An accented neighbour is already high; it can raise a piece on
        # its left but never needs to be raised in the forward pass.
        for following in contexts if height == HEIGHTS[-1] else contexts[:1]:
            backward.append(
                f"rsub {glyph_class(starts)}' {following} {glyph_class(after)} by {glyph_class(higher)};"
            )
        forward.append(f"sub {glyph_class(before)} @TitloBases {glyph_class(ends)}' lookup {name};")
    contextual("TitloBackward", backward)
    contextual("TitloForward", forward)
    lines.append("feature ccmp {")
    lines.extend(f"lookup {name};" for name in order)
    lines.append("} ccmp;")
    with TemporaryDirectory() as directory:
        features = Path(directory) / "titlo.fea"
        features.write_text("\n".join(lines), encoding="ascii")
        font.mergeFeature(str(features))
    if not set(order).issubset(font.gsub_lookups):
        raise ValueError("FontForge did not import all spanning titlo lookups")


def main():
    font = fontforge.open(str(SOURCE))
    if font.em != 1000:
        raise ValueError("The titlo design requires Monomakh's 1000-unit em")
    # Replace our lookups but reuse the glyph slots on subsequent runs.
    for name in reversed(font.gsub_lookups + font.gpos_lookups):
        if name.startswith("Titlo"):
            font.removeLookup(name)
    bases, vowels, accents = collect_inputs(font)
    groups = group_bases(font, bases)
    variants = add_marks(font, groups)
    add_substitutions(font, groups, variants, vowels, accents)
    # Keep the existing typographic and hhea line spacing. Only enlarge the
    # Windows clipping bound for the raised right terminal.
    font.os2_winascent = max(font.os2_winascent, HEIGHTS[-1] + 109)
    # FontForge reverses the order of localized feature names on each save.
    with TemporaryDirectory() as directory:
        path = str(Path(directory) / "Monomakh.sfd")
        font.save(path)
        font.close()
        font = fontforge.open(path)
        font.save(str(SOURCE))
        font.close()


if __name__ == "__main__":
    main()

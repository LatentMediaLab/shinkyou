"""
The verse the panel bears while the Entity speaks: each utterance set down anew
as a short poem in the seeker's tongue (in Japanese a haiku, its on counted with
pykakasi), sized to stand large, and never as prose. When no poem will come, a
few words naming its heart (epigraph); failing those, the god's seal.
"""

from __future__ import annotations

import re

from entity.oracle import MindClient, forsakes_voice, generate, unquote
from entity.prompts import (
    EPIGRAPH_PROMPT,
    INSCRIPTION_FORMS,
    INSCRIPTION_PROMPT,
    INSCRIPTION_PUNCTUATION,
    SEAL,
)
from panel.drawing import fits, parted
from shared.tongues import CHARACTER_COUNTED, LANGUAGE_NAMES, MARKDOWN_RE, TAG_RE

HAIKU_ON = (5, 7, 5)
HAIKU_ROUNDS = 2   # of ten haiku each, to find or assemble one in true form
# Kana that join the one before into a single on, and marks that take none.
NO_ON = set("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ、。「」『』！？!? 　")
# The haiku's on are counted from each line read aloud, if pykakasi is here to read it.
try:
    import pykakasi
except ImportError:
    pykakasi = None
_kakasi = None

# The verse on the panel: short enough to stand large, for every line break costs
# a whole line or column. Asked for this many; only past half again as many is it
# asked again, and even then it may stand if nothing nearer comes.
INSCRIPTION_WORDS = 30
INSCRIPTION_CJK_CHARS = 48
INSCRIPTION_SLACK = 1.5
INSCRIPTION_LINES = 6

# Verse that speaks of the task instead of performing it ("Here is a poem…", "I
# cannot turn this into…", "six words per line"): the Entity's words say "you",
# and may be mistaken for a request. Only talk of the task is caught, never a
# poem's own words: a breath that counts down, the characters of a name, the
# verse of a hymn, the hours a clock 刻む are the poem's.
META_RE = re.compile(
    r"\b(here('s| is)|(this|my) (poem|verse|haiku|stanza)|the (poem|haiku|inscription)"
    r"|inscrib\w*|the god|god's words|the passage|the spoken words"
    r"|you('ve| have)? (gave|given) me|tell me what"
    r"|I (cannot|can ?not|can't|will not|won't) (turn|make|carve|write|do)"
    r"|word count|syllables?|[0-9]+ (words?|lines?|characters?|on)"
    r"|(words?|characters?|syllables?) (per|a|in each|on each) line)\b"
    r"|この(詩|句|俳句)|俳句|碑文|文字数|音数|五七五|[0-9０-９]+音",
    re.IGNORECASE,
)
EPIGRAPH_FEW = {"en": "three to eight words", "ja": "five to fifteen characters"}
EPIGRAPH_MOST = {"en": 10, "ja": 20}   # words, or characters
EPIGRAPH_TRIES = 3

# The marks of prose, never in verse: dashes of every kind (a hyphen only when it
# stands apart; never the long vowel ー), colons and semicolons.
PROSE_MARKS_RE = re.compile(r"\s*(?:[—–―‒:;：；]|--+|(?<=\s)-(?=\s))\s*")


def format_inscription(text: str) -> str:
    # The verse, cleaned, its line breaks kept (even when they come back escaped).
    text = MARKDOWN_RE.sub("", TAG_RE.sub("", text)).replace("\\n", "\n")
    lines = (unquote(" ".join(line.rstrip("\\").split())) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def copied(poem: str, utterance: str) -> bool:
    # The spoken words handed back as they stand.
    plain = lambda s: re.sub(r"\W+", "", s).lower()
    return plain(poem) == plain(utterance)


def reflowed(verse: str) -> str:
    # Each line too wide for the panel parted where it reads best; if any was,
    # each line of the poem becomes a stanza of its own, so its parts read as one.
    parts = [parted(line) for line in verse.splitlines() if line.strip()]
    if all(len(p) == 1 for p in parts):
        return verse
    return "\n\n".join("\n".join(p) for p in parts)


def measure(text: str, language: str) -> int:
    # Words, or for a tongue without spaces, its characters, marks not counted.
    if language in CHARACTER_COUNTED:
        return len(re.sub(r"\W+", "", text))
    return len(text.split())


def undistilled(poem: str, utterance: str, language: str) -> bool:
    # The spoken words handed back as they stand, or near as many: not yet verse.
    # Qwen does this in Japanese nearly always, a line to each sentence, and fits()
    # alone lets it through, for a long text still fits the panel set small.
    if copied(poem, utterance):
        return True
    return measure(poem, language) > inscription_limit(language) * INSCRIPTION_SLACK


def inscription_limit(language: str) -> int:
    # The words, or characters, the verse is asked to keep within.
    return INSCRIPTION_CJK_CHARS if language in CHARACTER_COUNTED else INSCRIPTION_WORDS


def reading(line: str) -> str | None:
    # line as it is read aloud, in hiragana; None without pykakasi to read it.
    global _kakasi
    if pykakasi is None:
        return None
    if _kakasi is None:
        _kakasi = pykakasi.kakasi()
    return "".join(item["hira"] for item in _kakasi.convert(line))


def on_count(kana: str) -> int:
    return sum(c not in NO_ON and "\u3041" <= c <= "\u30ff" for c in kana)


def unhaiku(poem: str) -> tuple[str, int] | None:
    # What keeps poem from being a haiku, and by how many on it strays, or None.
    # Each line is read aloud and its on counted. Without a reading only a line
    # too long is caught: none holds fewer on than it has characters, joining kana
    # and marks apart, and one over is let pass, as poets let it.
    lines = [line for line in poem.splitlines() if line.strip()]
    if len(lines) != len(HAIKU_ON):
        return f"It has {len(lines)} lines, not three.", 99
    faults, astray = [], 0
    for line, on in zip(lines, HAIKU_ON):
        kana = reading(line)
        if kana is None:
            least = sum(c not in NO_ON for c in line)
            if least > on + 1:
                faults.append(f"「{line}」 is longer than {on} on.")
                astray += least - on
        elif (count := on_count(kana)) != on:
            faults.append(f"「{line}」 is read {kana}, {count} on, where it must be {on}.")
            astray += abs(count - on)
    return ("\n".join(faults), astray) if faults else None


def haiku_lines(raw: str) -> list[list[str]]:
    # The haiku in a reply of many, blank lines between them; each three lines,
    # stripped of numbering, quotation and the marks of prose.
    poems = []
    for block in re.split(r"\n\s*\n", raw):
        lines = []
        for line in block.splitlines():
            line = re.sub(r"^\s*(?:[0-9０-９]+[.．、)）]|[-*・])\s*", "", line)
            line = unmarked(unquote(line.strip(" 　、。")), "ja").replace("　", "").replace(" ", "")
            if line:
                lines.append(line)
        if len(lines) == len(HAIKU_ON) and not any(
            forsakes_voice(l) or META_RE.search(l) for l in lines
        ):
            poems.append(lines)
    return poems


def assembled(poems: list[list[str]]) -> list[str] | None:
    # A haiku of five, seven and five on: one of poems whole if one is so, or
    # else the best put together from their lines, a seven between two fives,
    # each preferably from the same poem as the seven, and in its own place.
    for poem in poems:
        if unhaiku("\n".join(poem)) is None:
            return poem
    lines = [(n, place, line, on_count(reading(line)))
             for n, poem in enumerate(poems) for place, line in enumerate(poem)]
    fives = [l for l in lines if l[3] == 5]
    best, best_score = None, -1
    for seven in (l for l in lines if l[3] == 7):
        for first in fives:
            for last in fives:
                if first[2] == last[2]:
                    continue
                score = (2 * (first[0] == seven[0]) + 2 * (last[0] == seven[0])
                         + (first[0] == last[0]) + (first[1] == 0) + (seven[1] == 1)
                         + (last[1] == 2))
                if score > best_score:
                    best, best_score = [first[2], seven[2], last[2]], score
    return best


def carve_haiku(client: MindClient, system: str, utterance: str) -> str | None:
    """
    The utterance as a haiku in true five, seven and five on. The model cannot
    count on, so it is asked for many haiku at once; each line is read aloud and
    counted, and one that keeps the form is taken, or one assembled from the
    lines that do. Failing that, the haiku nearest the form; None if none came.
    """
    asked = [{"role": "user", "content": (
        "The god has just said this aloud to the seeker.\n\n"
        f"<spoken>\n{utterance}\n</spoken>\n\n"
        "Carve it now as ten different haiku of the god's, each of three lines, with a blank "
        "line between them, some with very short lines. Nothing else."
    )}]
    poems: list[list[str]] = []
    for _ in range(HAIKU_ROUNDS):
        poems += haiku_lines(generate(client, system, asked, 900, think=False))
        poem = assembled(poems)
        if poem is not None and fits("\n".join(poem)):
            return "\n".join(poem)
    if not poems:
        return None
    nearest = min(poems, key=lambda p: (unhaiku("\n".join(p)) or ("", 0))[1])
    print(f"  [no haiku kept its form; the nearest of {len(poems)}]")
    return "\n".join(nearest) if fits("\n".join(nearest)) else None


def unmarked(text: str, language: str) -> str:
    # Dashes, colons and semicolons, the marks of prose, made pauses: a comma
    # (、 in Japanese) within a line, nothing at either end of it.
    pause = "、" if language in CHARACTER_COUNTED else ", "
    lines = []
    for line in text.split("\n"):
        plain = PROSE_MARKS_RE.sub(pause, line)
        if plain != line:
            plain = re.sub(r"(,\s*|、)(?=[,.!?、。！？])", "", plain).strip(" ,、")
            if not plain:
                continue
        lines.append(plain)
    return "\n".join(lines)


def epigraph(client: MindClient, utterance: str, language: str = "en") -> str:
    """
    A few words naming the heart of utterance, for the panel when no poem would
    come; failing those, the god's seal. Never the spoken words themselves.
    """
    few = EPIGRAPH_FEW.get(language, EPIGRAPH_FEW["en"])
    system = EPIGRAPH_PROMPT.format(few=few, language=LANGUAGE_NAMES.get(language, language))
    asked = [{"role": "user", "content": (
        "The god has just said this aloud to the seeker.\n\n"
        f"<spoken>\n{utterance}\n</spoken>\n\n"
        f"Name its heart now, in {few}."
    )}]
    most = EPIGRAPH_MOST.get(language, EPIGRAPH_MOST["en"])
    for _ in range(EPIGRAPH_TRIES):
        words = unmarked(format_inscription(generate(client, system, asked, 80, think=False)), language)
        joiner = "" if language in CHARACTER_COUNTED else " "
        words = joiner.join(words.split()).strip(" ,、")
        shown = words if language in CHARACTER_COUNTED else reflowed(words)
        if (words and not copied(words, utterance) and measure(words, language) <= most
                and not forsakes_voice(words) and not META_RE.search(words) and fits(shown)):
            print(f"  [no poem would come; a few words are carved: {words!r}]")
            return shown
        print(f"  [the few words were unworthy: {words[:60]!r}]")
    print("  [not even a few words would come; the seal is carved]")
    return SEAL.get(language, SEAL["en"])


def inscription_budget(language: str) -> str:
    # How much of the narrow panel a poem may fill, as the model is told it.
    if language == "ja":
        return "three lines of five, seven and five on"
    if language in CHARACTER_COUNTED:
        return f"no more than {INSCRIPTION_CJK_CHARS} characters in all"
    return f"no more than {INSCRIPTION_WORDS} words in all"


def verse_faults(
    poem: str, verse: str, utterance: str, language: str, budget: str
) -> list[tuple[str, int]]:
    """
    What keeps poem from the panel: for each fault, what to tell the model, and how
    far astray it went (-1: never carved). verse is poem with prose's marks made pauses.
    """
    haiku = language == "ja"
    form = "a haiku" if haiku else f"two to {INSCRIPTION_LINES} short lines of poetry"
    lines = [l for l in poem.splitlines() if l.strip()]
    faults: list[tuple[str, int]] = []
    if not verse:
        faults.append((f"Carve the god's words into {form}, {budget}.", -1))
    if copied(poem, utterance):
        faults.append((f"Those are the spoken words themselves, not a poem. Carve them into "
                       f"{form}, {budget}. Keep the verdict in an image and let the rest go.", -1))
    elif undistilled(poem, utterance, language):
        size = measure(poem, language)
        counted = "characters" if language in CHARACTER_COUNTED else "words"
        faults.append((f"That is {size} {counted}, more than the narrow panel holds. Carve it "
                       f"again as {form}, {budget}, keeping only the image that carries the "
                       "verdict.", size - inscription_limit(language)))
    if META_RE.search(verse) or forsakes_voice(verse):
        # Talk of the task, or a voice not the god's: never carved, and told so.
        faults.append((f"Give the poem alone, in the god's voice to the seeker, with no word "
                       f"about the poem, its lines or its words: {form}, {budget}.", -1))
    if PROSE_MARKS_RE.search(poem):
        # Prose's marks, and so prose's thinking: asked again, it breaks the line.
        faults.append(("Dashes, colons and semicolons belong to prose. Carve it again as a "
                       f"poem with none of them, breaking the line wherever one stood, {budget}.", 1))
    if not haiku and len(lines) > INSCRIPTION_LINES:
        faults.append((f"That is {len(lines)} lines, prose cut into pieces. Carve it again as "
                       f"{form}, {budget}.", 3))
    # A line too wide for the narrow panel is no fault: reflowed() turns it where
    # it breathes. Told of it, the model only cuts more lines than it may.
    if haiku and (fault := unhaiku(verse)) is not None:
        faults.append((f"That is not yet a haiku.\n{fault[0]}\n"
                       f"Carve it again as a haiku, {budget}, with no punctuation.", fault[1]))
    return faults


def inscribe(client: MindClient, utterance: str, language: str = "en") -> str:
    """
    The verse the panel bears while utterance is spoken. An English line too wide
    to stand whole becomes a stanza of its own, so it still reads as one line. If
    no verse keeps the voice and fits, a few words naming its heart (epigraph),
    never the spoken words themselves. None bears a dash, a colon or a semicolon.
    """
    haiku = language == "ja"
    budget = inscription_budget(language)
    system = INSCRIPTION_PROMPT.format(
        form=INSCRIPTION_FORMS.get(language, INSCRIPTION_FORMS["en"]).format(budget=budget),
        language=LANGUAGE_NAMES.get(language, language),
        punctuation=INSCRIPTION_PUNCTUATION.get(language, INSCRIPTION_PUNCTUATION["en"]),
    )
    asked = [{"role": "user", "content": (
        "The god has just said this aloud to the seeker.\n\n"
        f"<spoken>\n{utterance}\n</spoken>\n\n"
        f"Carve it now as the god's own poem, {budget}, far fewer than were spoken."
    )}]
    if haiku and pykakasi is not None:
        verse = carve_haiku(client, system, utterance)
        if verse is not None:
            return verse
    history = asked
    # Told what it did wrong, it mends it: asked again the same way, it errs again.
    # The haiku is tried longest, for the model cannot count on, only be told them.
    tries = 5 if haiku else 4
    # Every poem that may stand, and how far astray it went: if none keeps its form,
    # the panel bears the nearest, never the spoken words set small as prose.
    nearest: tuple[int, str] | None = None
    for _ in range(tries):
        poem = format_inscription(generate(client, system, history, 300, think=False))
        verse = unmarked(poem, language)
        faults = verse_faults(poem, verse, utterance, language, budget)
        shown = verse if language in CHARACTER_COUNTED else reflowed(verse)
        if all(a >= 0 for _, a in faults) and fits(shown):
            astray = sum(a for _, a in faults)
            if astray == 0:
                return shown
            if nearest is None or astray < nearest[0]:
                nearest = (astray, shown)
        if faults:
            history = [*asked, {"role": "assistant", "content": poem},
                       {"role": "user", "content": faults[0][0]}]
        print(f"  [the verse was unworthy: {poem[:60]!r}]")
    if nearest is not None:
        print(f"  [no verse kept its form; the nearest, {nearest[0]} astray, is carved]")
        return nearest[1]
    return epigraph(client, utterance, language)

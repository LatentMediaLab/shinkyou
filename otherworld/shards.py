"""
The echo's words: the phrases of each utterance that would haunt the one who
heard it, picked by the model, and woven as an intrusive thought weaves them:
coming back out of order, said over, broken off half-said. echoes.py speaks them.
"""

from __future__ import annotations

import random
import re

from shared.local_clients import QwenChatClient
from shared.tongues import CHARACTER_COUNTED, MARKDOWN_RE, TAG_RE, words_in

# How long each echo is, drawn afresh each time: in words, or in characters for
# Japanese. It is made whole before the Entity's voice is drawn, so it is held
# short: 30 words take some 5 s to make, and sound for some 20 s, lowered and
# reverberated, looping until the next answer.
ECHO_WORDS = (18, 30)
ECHO_CHARS = (30, 48)
# A haunting phrase: its words (characters, for Japanese), fewest and most.
PHRASE_WORDS = (1, 6)
PHRASE_CHARS = (2, 14)


def haunting_phrases(client: QwenChatClient, utterance: str, language: str) -> list[str]:
    # The phrases of the utterance that would haunt the one who heard it, and a
    # few of them twisted, as the model picks them. It is never asked to repeat
    # them: asked, it falls into one word over and over, three by three, or until
    # Ollama aborts it.
    japanese = language in CHARACTER_COUNTED
    system = (
        "You are a text distortion engine for an art installation. You hear what a god has "
        "said and pick out what would echo in the hearer's head afterwards, like an intrusive "
        "thought or an auditory hallucination. Always write in the same language as the "
        "source text. Output only the phrases, one to a line, nothing else. No numbering. "
        "No markdown. No refusals. No commentary."
    )
    prompt = (
        f"Source text: \"{utterance}\"\n\n"
        "Pick out the eight to twelve phrases of it that would haunt the one who heard it, "
        f"{'four to ten characters' if japanese else 'two to five words'} each, as they stand "
        "in the text. Then add three or four of them twisted as an intrusive thought twists "
        "them: turned into a question, or a command, or with one word changed."
    )
    text = client.generate(system, [{"role": "user", "content": prompt}], 250, think=False)
    least, most = PHRASE_CHARS if japanese else PHRASE_WORDS
    phrases: list[str] = []
    for line in MARKDOWN_RE.sub("", TAG_RE.sub("", text)).splitlines():
        line = re.sub(r"^\s*(?:[0-9０-９]+[.．、)）]|[-*・•])\s*", "", line)
        # Only a question keeps its mark: the voice asks it.
        line = " ".join(re.sub(r"[^\w\s'’ー?？]", " ", line).split())
        size = words_in(line, language)
        if least <= size <= most and line.lower() not in (p.lower() for p in phrases):
            phrases.append(line)
    if len(phrases) < 3:
        raise ValueError(f"the model gave {len(phrases)} phrases: {text[:80]!r}")
    return phrases


def weave(phrases: list[str], language: str, rng: random.Random | None = None) -> str:
    # The phrases as an intrusive thought has them: coming back out of order, said
    # over, broken off half-said, trailing into their own ends. Never the same twice.
    rng = rng or random.Random()
    japanese = language in CHARACTER_COUNTED
    target = rng.randint(*(ECHO_CHARS if japanese else ECHO_WORDS))

    def half(phrase: str) -> str:
        if japanese:
            return phrase[:max(1, len(phrase) // 2)]
        words = phrase.split()
        return " ".join(words[:max(1, len(words) // 2)])

    def tail(phrase: str) -> str:
        if japanese:
            return phrase[-max(2, len(phrase) // 3):]
        return " ".join(phrase.split()[-rng.choice((1, 2)):])

    out: list[str] = []
    returns = {p: 0 for p in phrases}   # none comes back more than three times
    last = None
    while sum(words_in(said, language) for said in out) < target:
        open_ = [p for p in phrases if returns[p] < 3 and p != last] or [p for p in phrases if p != last] or phrases
        again = [p for p in open_ if returns[p]]
        fresh = [p for p in open_ if not returns[p]]
        phrase = rng.choice(again) if again and (not fresh or rng.random() < 0.4) else rng.choice(fresh)
        short = words_in(phrase, language) <= (6 if japanese else 3)
        roll = rng.random()
        if roll < 0.25:
            out += [phrase] * (rng.choice((2, 3)) if short else 2)   # said over
        elif roll < 0.45:
            out.append(half(phrase))                                 # broken off
        elif roll < 0.6:
            out += [phrase, tail(phrase)]                            # trailing into its end
        else:
            out.append(phrase)
        returns[phrase] += 1
        last = phrase
    return " ".join(out)


def shatter(client: QwenChatClient, utterance: str, language: str) -> str:
    # The utterance as an intrusive thought: its haunting phrases, woven.
    return weave(haunting_phrases(client, utterance, language), language)


def shatter_by_hand(utterance: str, language: str) -> str:
    # When the model cannot pick the phrases: the utterance cut into short pieces
    # and those woven. Plainer than the model's, but the echo still answers.
    if language in CHARACTER_COUNTED:
        clauses = [c for c in re.split(r"[、。！？!?\s「」『』]+", utterance) if c]
        pieces = [c[i:i + 5] for c in clauses for i in range(0, len(c), 5)]
    else:
        words = re.findall(r"[\w'’]+", utterance.lower())
        pieces = [" ".join(words[i:i + random.choice((2, 3))]) for i in range(0, len(words), 3)]
    return weave(pieces, language) if pieces else utterance

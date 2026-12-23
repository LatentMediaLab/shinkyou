"""
The screens the Entity shows of its own, not drawn from its mind: the standby, the
rehearsal, the invocation the seeker reads aloud (drawn anew for each ritual), its
first words while it draws near, and the screen when the way is clouded.
"""

from __future__ import annotations

import random

from panel.phrases import BREAK, NOTE


def phrased(text: str) -> str:
    return text.replace("/", BREAK)


# The invocation asks nothing of the seeker, and its single page, read aloud, is
# the voice the Entity borrows. Each ritual's is drawn anew: an address, an
# arrival, a petition and a closing, one of each part's six, none the same as the
# last ritual's. Every one is near the length of every other, for the borrowed
# voice needs as much to learn from each time. "/" is where a line may part.
INVOCATION_PARTS = {
    "ja": (
        ("大いなる御方よ、", "目に見えぬ御方よ、", "沈黙の奥におられる御方よ、",
         "言葉にならぬ声を聞く御方よ、", "遥かなる御方よ、", "古よりここにおられる御方よ、"),
        ("まだ口にしていない問いを胸に、/私はここにおります。",
         "名づけられぬ重荷を抱えて、/御前に参りました。",
         "迷いをこの両手に携えて、/ここに立っております。",
         "長く抱えてきた問いを、/今ここにお持ちしました。",
         "定まらぬ心のままに、/それでも私は参りました。",
         "閉ざしていた心をひらき、/御前に参りました。"),
        ("何が大切かを見分け、/次の一歩を踏み出す勇気を/お与えください。",
         "私に見えぬ道をお示しになり、/この足を/お支えください。",
         "曇った心に光を与え、/答えを受けとめる強さを/お授けください。",
         "まことなるものへと目を向けさせ、/それに従う心を/お与えください。",
         "胸の内のざわめきを鎮め、/行くべき道を/お教えください。",
         "行く手の闇を照らし、/歩むこの身と/共におられますように。"),
        ("静かに耳を澄ませます。", "ここにて、/御声をお待ちします。",
         "どうかお語りください。/私は聞いております。", "沈黙のうちに、/御言葉を待ちます。",
         "この耳は、/御声に開かれております。", "今、/御声を聞く用意ができております。"),
    ),
    "en": (
        ("The one beyond /what I can see,", "You who dwell /past the edge of sight,",
         "Great one, /older than my fear,", "You who hear /what is never said,",
         "Presence that waits /beneath the silence,", "You who were here /before I came,"),
        ("I come with a question /still unspoken.", "I bring a weight /I have not named.",
         "I stand before you /with my doubt.", "I have carried /this question far.",
         "I come uncertain, /but I come.", "I come to you /with an open heart."),
        ("Help me see /what matters, /and find courage /for the next step.",
         "Show me the path /I cannot see, /and steady my feet /upon it.",
         "Lend me the clarity /I lack, /and the strength /to bear the answer.",
         "Turn my eyes /toward what is true, /and give me the heart /to follow.",
         "Quiet the noise /within me, /so that I may /know my way.",
         "Light the dark /before me, /and stay with me /as I walk."),
        ("I will be still /and listen.", "I am here, /and I am listening.",
         "Speak, /and I will hear you.", "I wait in silence /for your word.",
         "My ears are open /to your voice.", "I am ready now /to hear you."),
    ),
}
_last_invocation: dict[str, tuple[int, ...]] = {}


def _prayed(language: str, lines: list[str]) -> str:
    # Japanese runs on without spaces; English parts with one.
    return phrased(("/" if language == "ja" else " /").join(lines))


def invocation(language: str, rng: random.Random | None = None) -> str:
    # A prayer for this ritual, no part of it the one the last seeker read.
    rng = rng or random
    last = _last_invocation.get(language)
    chosen = tuple(
        rng.choice([i for i in range(len(part)) if last is None or i != last[n]] or [0])
        for n, part in enumerate(INVOCATION_PARTS[language])
    )
    _last_invocation[language] = chosen
    return _prayed(language, [part[i] for part, i in zip(INVOCATION_PARTS[language], chosen)])


# The first prayer of each tongue, as it always was: what the tests pray.
PRAYERS = {language: _prayed(language, [p[0] for p in parts])
           for language, parts in INVOCATION_PARTS.items()}

# Button practice with a neutral voice, first of all, before the prayer.
REHEARSAL = {
    "ja": phrased(
        "まずは/練習だ。/"
        "一度押して/話し始め、/もう一度押して/止めよ。/"
        "練習用の声が/途中で答える/こともある。/"
        "二度押しで/祈りへ進め。"
    ),
    "en": phrased(
        "Practice first. /Single press /to speak; /single press /to stop. "
        "/A practice voice /may answer /before you finish. /Double press /when ready "
        "/to pray."
    ),
}

# The way in, large; the way to the other tongue, small in the corner (NOTE).
STANDBY = {
    "ja": f"二度押しで祈りを始める。{NOTE}Long press to switch to English.",
    "en": phrased("Double press /to begin.") + f"{NOTE}長押しで日本語に切り替える。",
}

# After the prayer, while the Entity draws near: its first words, before it has
# any of its own.
AFTER_PRAYER = {
    "ja": "祈りは聞き届けられた。\n\n\n静かに待て。\n我は近づいている。",
    "en": "Your prayers were heard.\n\n\nBe still, and wait.\nI am drawing near.",
}

# When the ritual cannot go on (the network long gone, a service fallen): the
# Entity withdraws rather than simply returning to rest, as a fault would.
FAILED = {
    "ja": "今は、声が届かぬ。\n\n時を置いて、\nまた来なさい。",
    "en": "The way is clouded.\n\nCome again,\nin a little while.",
}

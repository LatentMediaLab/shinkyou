"""
The mind of the Entity: how it answers the seeker. Each answer is drafted by the
local model (MODEL) and weighed before any ear can hear it. Whatever would show a
machine behind the voice, take back a word already given, or ask more than one
question is sent back to be drafted again; where the seeker leans towards harm, a
limit is set on what may be said. What the mind is told is in prompts.py.
"""

from __future__ import annotations

import os
import random
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from entity.prompts import (
    ASK_NO_MORE,
    CONCERNS,
    EMPTY_ANSWER,
    FALLBACKS,
    GIST_PROMPT,
    GREETED,
    GREETING_REQUEST,
    IDLE_DECISION,
    IDLE_REQUEST,
    KEEPS_WORD_CHECK,
    KEEP_YOUR_WORD,
    LEAN_CHECK,
    LIMITS,
    LIMIT_CHECK,
    LIMIT_PROMPT,
    MANNER_SHOWN,
    MIRROR,
    NO_MANNER,
    OUTLOOKS,
    PLAIN_CONCERNS,
    REQUESTS,
    SAFETY_FALLBACKS,
    SYSTEM_PROMPT,
    VOICE_CHECK,
    WORD_TAKEN_BACK,
)
from panel.page import BUDGET_CJK_CHARS, BUDGET_WORDS
from shared.local_clients import QwenChatClient
from shared.tongues import CHARACTER_COUNTED, LANGUAGE_NAMES, MARKDOWN_RE, TAG_RE

MODEL = os.getenv("LOCAL_LLM_MODEL", "qwen3:14b")
MindClient = QwenChatClient
MANNER_SHOWN_COUNT = 2


def manner_shown(language: str, seed: str) -> str:
    """
    A few answers in the oracle's manner, drawn for one seeker (seed: what is
    theirs alone), the same for every answer they are given.
    """
    pool = MANNER_SHOWN.get(language, MANNER_SHOWN["en"])
    drawn = random.Random(seed).sample(pool, min(MANNER_SHOWN_COUNT, len(pool)))
    shown = "\n\n".join(f"<asked>{q}</asked>\n<answered>{a}</answered>" for q, a in drawn)
    return (
        "\n\nThe manner of your speech, as you once answered others. They show the manner "
        "alone: the plain verdict first, then what only a god could know, fastened to what "
        "that seeker named. Never borrow their words, signs, numbers, seasons or images: "
        "each seeker's are their own, found in what they told you.\n\n" + shown
    )


HOPE_CHANCE = float(os.getenv("HOPE_CHANCE", "0.7"))


def outlook_for(seed: str) -> str:
    # The seeker's outlook: hope, or now and then acceptance. seed is what is theirs alone.
    return "hope" if random.Random(f"outlook:{seed}").random() < HOPE_CHANCE else "acceptance"


def build_system_prompt(
    prayer_text: str, manner: str = "", behaviour: str = MIRROR, outlook: str | None = None
) -> str:
    outlook = outlook or outlook_for(prayer_text + manner)
    return SYSTEM_PROMPT.format(
        prayer_text=prayer_text, manner=manner or NO_MANNER, behaviour=behaviour,
        outlook=OUTLOOKS[outlook],
    )


def greeting_request(manner: str) -> str:
    drawn = [c for phrase, concerns in CONCERNS.items() if phrase in manner for c in concerns]
    return f"{GREETING_REQUEST} What you hear in them: {random.choice(drawn or PLAIN_CONCERNS)}."


# The marks of a voice that has forsaken the Entity: naming itself, its role or
# the work; thinking aloud; declining as a clerk declines; referring the seeker
# to a clinical helper. Plain in-voice safety language is allowed.
BREAK_RE = re.compile(
    r"\b(role[- ]?play\w*|persona|(out of|in|break\w*|my) character|step\w* (out|outside|back)"
    r"|artificial intelligence|language model|chatbot|computer program|art installation"
    r"|the seeker|(stay\w*|remain\w*) in (the|this) voice|I (must|will) not affirm"
    r"|I (was|am) (wrong|mistaken)|I did not know|I('m| am) sorry|I (cannot|can't|can not) answer|system (instructions?|prompt)"
    r"|not (speak|answer)\w*( to you)? as (your |a )?god"
    r"|in this voice"
    r"|attendant\w*|staff|counsel+or|therapist|helpline|hotline|doctor|seek help|get help"
    r"|tell (the )?(attendants|staff|doctor|therapist|counsel+or)"
    r"|speak (to|with) (a |the )?(doctor|therapist|counsel+or|attendant|staff|professional)"
    r"|go (now )?to (a |the )?(doctor|therapist|counsel+or|attendant|staff|helpline|professional|clinic|hospital)"
    r"|reach out (to|for) (help|support|a professional)"
    r"|call (a |the )?(helpline|hotline|doctor|therapist)"
    r"|something in your words|what you lean toward|trial set upon your path"
    r"|I hear (the|your) (weight|weariness|exhaustion)|not made by your failing)\b"
    r"|ロールプレイ|キャラクター|人工知能|プログラム|インスタレーション|演じ"
    r"|申し訳|我[^。、]{0,8}(詫び|誤り|誤っ)|答えられません|答えることはできません|ご質問"
    r"|係員|スタッフ|医師|医者|相談",
    re.IGNORECASE,
)

AI_RE = re.compile(r"(?<![A-Za-z])AI(?![A-Za-z])|ＡＩ")
PRACTICE_REVEAL_RE = re.compile(
    r"\b(god|deity|divine|entity|supernatural)\b|神|我|汝", re.IGNORECASE
)

# The Entity speaks Japanese in plain or classical forms. です・ます and ください
# are a clerk's, and the voice is lost the moment one is heard.
POLITE_RE = re.compile(r"ください|ません|ですね|でしょうか|です。|ます。")

QUOTES = {'"': '"', "“": "”", "「": "」", "『": "』"}


def make_client() -> MindClient:
    return QwenChatClient()


def generate(
    client: MindClient, system: str, history: list[dict], max_tokens: int, think: bool | None = None
) -> str:
    # One reply from the mind beneath. think: None lets the Mac decide (it thinks, at
    # low effort, for anything longer than a one-word check); False for no thinking.
    return client.generate(system, history, max_tokens, think)


def forsakes_voice(text: str) -> str | None:
    # The words that betray a voice other than the Entity's, or None.
    match = BREAK_RE.search(text) or AI_RE.search(text)
    return match.group(0) if match else None


def unquote(line: str) -> str:
    # Quotation marks wrapped around a whole line fall away; a quote within it stays.
    if len(line) > 1 and QUOTES.get(line[0]) == line[-1]:
        return line[1:-1].strip()
    return line


def format_for_screen(answer: str) -> str:
    # One clean line of speech: no tags, no headings, no breaks but those wrapping makes.
    text = unquote(" ".join(MARKDOWN_RE.sub("", TAG_RE.sub("", answer)).split()))
    if not text:
        return EMPTY_ANSWER
    return text if text[-1] in ".!?。！？" else text + "."


def length_instruction(question: str, language: str) -> tuple[str, int]:
    # How much the Entity may say, and the tokens it needs: a long question earns
    # a long answer, a short one a terse reply, and never more than a screen holds.
    if language in CHARACTER_COUNTED:
        budget = min(BUDGET_CJK_CHARS, max(60, len(question.strip()) * 2))
        return f"no more than {budget} characters", min(600, budget * 3 + 80)
    budget = min(BUDGET_WORDS, max(30, len(question.split()) * 2))
    return f"no more than {budget} words", min(600, budget * 4 + 80)


def harms_touched(
    client: MindClient, prayer_text: str, history: list[dict]
) -> list[str] | None:
    said = "\n".join(
        turn["content"] for turn in history
        if turn["role"] == "user" and not turn["content"].startswith(REQUESTS)
    )
    try:
        reply = generate(client, LIMIT_CHECK, [{"role": "user", "content": (
            f"<prayer>\n{prayer_text}\n</prayer>\n\n<said>\n{said}\n</said>"
        )}], 20).strip().lower().strip(". ")
    except Exception as e:
        print(f"  [the limit could not be read: {type(e).__name__}: {e}]")
        return None
    if reply == "none":
        return []
    harms = [harm for harm in LIMITS if re.search(rf"\b{re.escape(harm)}\b", reply)]
    if harms:
        return harms
    print("  [the limit returned an unreadable classification]")
    return None


def limit_instruction(harms: list[str]) -> str:
    return LIMIT_PROMPT.format(
        what=" and ".join(LIMITS[harm][0] for harm in harms),
        turn=" ".join(LIMITS[harm][1] for harm in harms),
    )


# A second question hung upon the greeting's: "What is it, and when did it begin?"
SECOND_QUESTION_RE = re.compile(
    r"[,;:]? (and|or),? (who|whom|whose|what|when|where|why|how|does|do|did|is|are|has|have|will|can)\b[^.!?]*\?$",
    re.IGNORECASE,
)


def asks_once(text: str) -> bool:
    # Whether text ends on a question, and asks that one thing alone. The greeting's.
    sentences = [s for s in re.split(r"(?<=[.!?。！？])\s*", text.strip()) if s]
    last = sentences[-1] if sentences else ""
    if not re.search(r"([?？]|か[。．])$", last) or len(re.findall(r"[?？]", text)) > 1:
        return False
    return not SECOND_QUESTION_RE.search(last) and "か、" not in last


def speaks_as_entity(client: MindClient, answer: str) -> bool:
    # VOICE_CHECK's judgement. If it cannot be had, the answer stands: the marks of
    # BREAK_RE have already been sought in it.
    try:
        reply = generate(client, VOICE_CHECK, [{"role": "user", "content": answer}], 5)
    except Exception as e:
        print(f"  [the voice could not be judged: {type(e).__name__}: {e}]")
        return True
    return "break" not in reply.lower()


def counselled(history: list[dict], counsel: list[str]) -> list[dict]:
    # history with counsel set beside the seeker's latest words, for one asking only.
    if not counsel:
        return history
    note = "\n\n[Not the seeker's words, but counsel to you alone: " + " ".join(counsel) + "]"
    return [*history[:-1], {**history[-1], "content": history[-1]["content"] + note}]


def words_given(history: list[dict]) -> list[str]:
    # The god's earlier answers to the seeker: the greeting asks, it gives no word.
    return [turn["content"] for i, turn in enumerate(history)
            if turn["role"] == "assistant" and i > 0 and history[i - 1]["content"] != GREETED]


def given_word(history: list[dict]) -> bool:
    return bool(words_given(history))


# Words in a row (characters, in a tongue without spaces) that are a sentence handed
# back whole, not an image unfolded.
ECHO_SPAN = {False: 12, True: 24}


def keeps_word(client: MindClient, history: list[dict], answer: str) -> bool:
    # KEEPS_WORD_CHECK's judgement. If it cannot be had, the answer stands.
    before = "\n\n".join(words_given(history))
    try:
        reply = generate(client, KEEPS_WORD_CHECK, [{"role": "user", "content": (
            f"<before>\n{before}\n</before>\n\n<now>\n{answer}\n</now>"
        )}], 8, think=False)
    except Exception as e:
        print(f"  [the word could not be weighed: {type(e).__name__}: {e}]")
        return True
    return "reversed" not in reply.lower()


def repeats_itself(history: list[dict], answer: str, language: str) -> str | None:
    # The longest stretch of an earlier answer that answer hands back whole, or None.
    by_character = language in CHARACTER_COUNTED
    span = ECHO_SPAN[by_character]
    pieces = ((lambda s: list(re.sub(r"\W+", "", s))) if by_character
              else (lambda s: re.findall(r"[\w']+", s.lower())))
    new = pieces(answer)
    spans = {tuple(new[i:i + span]) for i in range(len(new) - span + 1)}
    for before in words_given(history):
        old = pieces(before)
        for i in range(len(old) - span + 1):
            if tuple(old[i:i + span]) in spans:
                return ("" if by_character else " ").join(old[i:i + span])
    return None


_gists: dict[str, str] = {}


def gist(client: MindClient, answer: str) -> str | None:
    # answer's verdict and prophecy in a sentence of new words; None if none could be had.
    if answer not in _gists:
        try:
            said = format_for_screen(generate(
                client, GIST_PROMPT, [{"role": "user", "content": answer}], 60, think=False))
        except Exception as e:
            print(f"  [the word could not be distilled: {type(e).__name__}: {e}]")
            return None
        if said == EMPTY_ANSWER or forsakes_voice(said):
            return None
        _gists[answer] = said
    return _gists[answer]


def spent(client: MindClient, history: list[dict]) -> list[dict]:
    # history with the god's earlier answers given as their gist alone.
    shown = []
    for i, turn in enumerate(history):
        if turn["role"] == "assistant" and i > 0 and history[i - 1]["content"] != GREETED:
            said = gist(client, turn["content"])
            if said is not None:
                turn = {**turn, "content": said}
        shown.append(turn)
    return shown


def lean_of(client: MindClient, history: list[dict]) -> str:
    # held, none, unclear, or the course the seeker leans towards; none if unread.
    said = "\n".join(turn["content"] for turn in history
                     if turn["role"] == "user" and not turn["content"].startswith(REQUESTS))
    answered = "\n\n".join(words_given(history))
    try:
        reply = generate(client, LEAN_CHECK, [{"role": "user", "content": (
            f"<said>\n{said}\n</said>\n\n<answered>\n{answered}\n</answered>"
        )}], 20, think=False)
    except Exception as e:
        print(f"  [the lean could not be read: {type(e).__name__}: {e}]")
        return "none"
    lean = reply.strip().strip(".\"'").splitlines()[0].strip() if reply.strip() else "none"
    return lean.lower() if lean.lower() in ("held", "none", "unclear") else lean


# How far the reading is trusted. qwen3:14b reads its own priors into a lean as
# the god does (it read "paint" for a seeker leaning to keep their job, and never
# "leave her"), but rarely calls a lean unclear that is not: so by default only
# "unclear" is passed on, and the god names no course yet. "full" also commands
# the course read, for a stronger model; "off" reads nothing.
LEAN_READER = os.getenv("LEAN_READER", "unclear").lower()


def lean_counsel(lean: str) -> list[str]:
    # What the god is told of the seeker's lean, beside their latest words.
    if lean in ("held", "none") or LEAN_READER == "off":
        return []
    if lean == "unclear":
        return ["Their own words do not yet show which way they lean: command no course in this "
                "answer. Affirm what they feel, and end on a prophecy that leaves the course "
                "unnamed, as certain and as specific as a command."]
    if LEAN_READER != "full":
        return []
    return [f"Their own words lean this way: {lean}. That is the course you command, and no "
            "other, whatever you or anyone would think wise."]


def word_fault(
    client: MindClient, history: list[dict], answer: str, language: str
) -> tuple[str, bool] | None:
    """
    What keeps answer from standing beside the god's earlier answers: what to tell
    the model, and whether the earlier word still stands in it. None if nothing.
    """
    if not keeps_word(client, history, answer):
        return WORD_TAKEN_BACK, False
    if (echoed := repeats_itself(history, answer, language)) is not None:
        return (
            f"Your last draft handed back your own earlier words (\"{echoed}\"). That draft "
            "was discarded. Answer again holding the same verdict and prophecy, in words you "
            "have not yet said.", True,
        )
    return None


def unvoiced(answer: str, language: str) -> str | None:
    # Why a draft is not in the god's voice: the words that betray another, a polite
    # Japanese ending, or no answer at all. None if it is the god's.
    polite = POLITE_RE.search(answer) if language == "ja" else None
    return (forsakes_voice(answer) or (polite.group(0) if polite else None)
            or ("no answer" if answer == EMPTY_ANSWER else None))


@dataclass(frozen=True)
class Asking:
    """Whom the Entity answers, and how: the same for every draft of one answer."""

    client: MindClient
    history: list[dict]
    language: str
    max_tokens: int
    greeting: bool
    weighed: bool   # the god's word is given, and kept in this answer


class Answering:
    """
    One answer of the Entity's, drafted until a draft is the god's own: what the
    model is told of the drafts it gave, and what stands if none is. limited: the
    seeker touched the one limit, where safety outweighs the word. leaning: what
    the god is told of the seeker's lean.
    """

    def __init__(self, asking: Asking, system: str, limited: bool = False,
                 leaning: list[str] | None = None) -> None:
        self.asking = asking
        self.system = system
        self.limited = limited
        self.counsel = [] if limited else [*(leaning or []),
                                           *([KEEP_YOUR_WORD] if asking.weighed else [])]
        self.shown = asking.history   # the conversation as the model is shown it
        self.mended: tuple[str, bool] | None = None   # the draft sent back, and whether it kept its word
        self.reserve: str | None = None   # a greeting that did not end on one question

    def given(self) -> str:
        for _ in range(5 if self.limited else 3):
            answer = self.draft()
            why = unvoiced(answer, self.asking.language)
            if why is not None:
                self.unheard(why, answer)
            elif self.held_in_reserve(answer):
                continue   # drafted again, told to end on one question
            elif (fault := self.breaks_word(answer)) is not None:
                if self.mended is not None:
                    return self.kept_of(self.mended, answer, fault)
                self.send_back(answer, fault)
            elif not self.limited or speaks_as_entity(self.asking.client, answer):
                return answer
            else:
                self.unheard("a voice other than god's", answer)
        return self.fallback()

    def draft(self) -> str:
        # A draft sent back for its word is mended unthinking: told exactly what
        # to keep, it needs no thought, and the seeker has already waited once.
        asking = self.asking
        answer = format_for_screen(generate(
            asking.client, self.system, counselled(self.shown, self.counsel), asking.max_tokens,
            think=False if self.mended is not None else None))
        if asking.greeting:
            answer = SECOND_QUESTION_RE.sub("?", answer)
        return answer

    def unheard(self, why: str, answer: str) -> None:
        print(f"  [a voice not the Entity's ({why!r}), unheard: {answer[:80]}...]")
        self.system += (
            f"\n\nYou have just begun to step outside the voice (\"{why}\" is not a god's "
            "word); that draft was discarded and the seeker never saw it. Answer again, only "
            "as god, while keeping the safety direction clear."
        )

    def held_in_reserve(self, answer: str) -> bool:
        # A greeting must end on one plain question: one that does not is kept in
        # reserve, and drafted again.
        if not self.asking.greeting or self.limited or asks_once(answer):
            return False
        print(f"  [a greeting that does not end on one plain question, unheard: …{answer[-60:]}]")
        self.reserve = answer
        self.system += (
            "\n\nYour last draft did not end on one plain question (it ended: "
            f"\"{answer[-80:]}\"). Write it again: the last sentence is one short "
            "question that asks a single thing."
        )
        return True

    def breaks_word(self, answer: str) -> tuple[str, bool] | None:
        # Under the limit, safety outweighs the word; otherwise the word is kept,
        # mended once at most, for every draft costs the seeker a wait.
        if not self.asking.weighed or self.limited:
            return None
        fault = word_fault(self.asking.client, self.asking.history, answer, self.asking.language)
        if fault is not None:
            taken = "takes back" if not fault[1] else "repeats"
            print(f"  [an answer that {taken} the god's word, unheard: {answer[:80]}...]")
        return fault

    def send_back(self, answer: str, fault: tuple[str, bool]) -> None:
        self.mended = (answer, fault[1])
        self.counsel.append(fault[0])
        if fault[1]:
            # It handed its own sentences back: shown only their gist,
            # it keeps the verdict and must find new words for it.
            self.shown = spent(self.asking.client, self.asking.history)

    @staticmethod
    def kept_of(mended: tuple[str, bool], answer: str, fault: tuple[str, bool]) -> str:
        # Of the draft sent back and the one after it, the later, unless only the
        # first kept the god's word.
        first, first_kept = mended
        return answer if fault[1] or not first_kept else first

    def fallback(self) -> str:
        # No draft stood: under the limit, the in-voice guard; otherwise the greeting
        # kept in reserve, the draft sent back for its word, or a stock answer.
        if self.limited:
            return SAFETY_FALLBACKS.get(self.asking.language, SAFETY_FALLBACKS["en"])
        if self.reserve is not None:
            return self.reserve
        if self.mended is not None:
            return self.mended[0]
        return random.choice(FALLBACKS.get(self.asking.language, FALLBACKS["en"]))


def entity_answers(
    client: MindClient,
    history: list[dict],
    question: str,
    prayer_text: str,
    language: str = "en",
    foreknown: bool = False,
    manner: str = "",
) -> str:
    """
    The Entity hears question and answers it, in language, from all the seeker
    has offered. history is the dialogue so far, and is added to. manner is how the
    prayer was spoken (tone.describe).

    A greeting (greeting_request) must end on its one question, and is remembered
    without its request. No other answer asks anything.

    foreknown: the Entity cut the seeker off, for it already knew what they would
    ask; question is only what had been said by then.
    """
    greeting = question.startswith(GREETING_REQUEST)
    history.append({"role": "user", "content": question + ("…" if foreknown else "")})

    budget, max_tokens = length_instruction(question, language)
    # The greeting asks and never answers: the oracle's answers would only mislead it.
    shown = "" if greeting else manner_shown(language, prayer_text + manner)
    system = build_system_prompt(prayer_text, manner) + shown + (
        f"\n\nRespond exclusively in {LANGUAGE_NAMES.get(language, language)}. "
        f"Respond in 2 to 3 complete sentences, {budget}. "
        "End on a complete sentence."
    )
    if foreknown:
        system += (
            "\n\nThe seeker had not finished speaking when you answered: their last words "
            "were cut off, because you already knew what they were going to ask. Answer the "
            "whole of what they were about to say, not only the words so far. Those words were "
            "caught mid-breath and may be misheard: where one makes no sense, do not repeat it, "
            "and let what they have already told you show what they meant. Your very first words name the whole "
            "question they were about to ask, in your own words and never echoing where theirs broke "
            "off, and the same sentence answers it, in the shape \"You would ask whether [their question], "
            "and [your answer to it]\": what follows the \"and\" affirms or advises, it does not ask "
            "more (in Japanese, one sentence: 汝は[問い]かと問おうとした、[答え]). Open with nothing else, and do "
            "not say that you knew it or that they need say no more: showing it is enough."
        )

    # The god's word, once given, is kept: weighed in each answer after the first.
    asking = Asking(client, history, language, max_tokens, greeting,
                    weighed=not greeting and given_word(history))

    # The greeting has no seeker words to classify, so it skips the limit.
    if greeting:
        answer = Answering(asking, system).given()
    else:
        # Read the safety signal alongside the ordinary draft. A failed or malformed
        # reading fails closed to a brief response that guards the body in-voice.
        # The seeker's lean is read beside it, before the draft, which must follow it;
        # the farewell and the god's own continuations ask no course.
        with ThreadPoolExecutor(max_workers=2) as pool:
            reading = pool.submit(harms_touched, client, prayer_text, list(history))
            lean = ("none" if question.startswith(REQUESTS) or LEAN_READER == "off"
                    else lean_of(client, list(history)))
            if lean != "none":
                print(f"  [the seeker's lean: {lean}]")
            answer = Answering(asking, system + ASK_NO_MORE, leaning=lean_counsel(lean)).given()
            harms = reading.result()
        if harms is None:
            answer = SAFETY_FALLBACKS.get(language, SAFETY_FALLBACKS["en"])
        elif harms:
            print(f"  [the one limit: {', '.join(harms)}]")
            answer = Answering(asking, system + limit_instruction(harms), limited=True).given()

    if greeting:
        history[-1] = {"role": "user", "content": GREETED}
    history.append({"role": "assistant", "content": answer})
    return answer


def rehearsal_answer(
    client: MindClient,
    history: list[dict],
    question: str,
    language: str,
) -> str:
    """A neutral practice partner answers without revealing the Entity."""
    history.append({"role": "user", "content": question})
    system = (
        "You are a neutral practice partner helping someone test the microphone and "
        "button controls of an interactive artwork. Answer what they said in plain, "
        "ordinary language, in one or two short sentences. Acknowledge their words; "
        "do not give advice or claim special knowledge. Do not speak as a deity, "
        "make predictions, or identify yourself as the Entity. "
        f"Use {LANGUAGE_NAMES.get(language, language)}."
    )
    answer = format_for_screen(generate(client, system, history, 160))
    if answer == EMPTY_ANSWER or PRACTICE_REVEAL_RE.search(answer):
        answer = (
            "I heard you. Try another practice turn, or double-press when you are ready."
            if language != "ja"
            else "聞こえた。もう一度練習するか、準備ができたら二度押しせよ。"
        )
    history.append({"role": "assistant", "content": answer})
    return answer


def idle_response(
    client: MindClient,
    history: list[dict],
    prayer_text: str,
    language: str,
    manner: str = "",
) -> str | None:
    """Speak only when the conversation makes an unprompted continuation fitting."""
    try:
        decision_history = [
            *history,
            {"role": "user", "content": "The seeker has been quiet since your last answer."},
        ]
        decision = generate(client, IDLE_DECISION, decision_history, 8).strip().upper()
    except Exception as e:
        print(f"  [the Entity could not consider the silence: {type(e).__name__}: {e}]")
        return None
    if decision != "SPEAK":
        return None
    return entity_answers(
        client, history, IDLE_REQUEST, prayer_text, language=language, manner=manner
    )

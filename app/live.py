"""Helpers for hands-free calls: cancellable turns, sentence audio and call openings."""

from contextlib import contextmanager
from difflib import SequenceMatcher
import re
import threading
import unicodedata


class TurnCancelled(Exception):
    """The caller interrupted this turn, so its reply must not be produced."""


_locks = {}
_locks_guard = threading.Lock()


class Turn:
    """One streamed turn. `send` receives events; `cancel` is set when the caller interrupts."""

    def __init__(self, send):
        self.send = send
        self.cancel = threading.Event()
        self._session_id = None

    def check(self):
        if self.cancel.is_set():
            raise TurnCancelled()

    def hold(self, session_id):
        """Serialize turns of one session so an interrupted turn cannot overwrite the next."""
        if self._session_id is not None:
            return
        with _locks_guard:
            entry = _locks.setdefault(session_id, [threading.Lock(), 0])
            entry[1] += 1
        try:
            while not entry[0].acquire(timeout=0.05):
                self.check()
        except TurnCancelled:
            self._forget(session_id)
            raise
        self._session_id = session_id

    def release(self):
        if self._session_id is not None:
            _locks[self._session_id][0].release()
            self._forget(self._session_id)
            self._session_id = None

    @staticmethod
    def _forget(session_id):
        with _locks_guard:
            _locks[session_id][1] -= 1
            if not _locks[session_id][1]:
                del _locks[session_id]

    def run(self, function):
        """Run a blocking provider call, but stop waiting for it once the turn is cancelled."""
        self.check()
        outcome = {}
        done = threading.Event()

        def work():
            try:
                outcome["value"] = function()
            except BaseException as exc:  # Re-raised in the waiting thread.
                outcome["error"] = exc
            finally:
                done.set()

        threading.Thread(target=work, daemon=True).start()
        while not done.wait(0.05):
            self.check()
        self.check()
        if "error" in outcome:
            raise outcome["error"]
        return outcome["value"]


@contextmanager
def finishing(turn):
    try:
        yield turn
    finally:
        turn.release()


_BOUNDARY = re.compile(r"(?<=[.!?।])\s+|\n+")
_ABBREVIATION = re.compile(r"(?:^|\s)(?:rs|no|mr|mrs|ms|dr|approx)\.$", re.IGNORECASE)
MIN_SENTENCE_CHARACTERS = 12


def split_sentences(text):
    """Split a finished reply into speakable parts without leaving tiny fragments."""
    parts = []
    for piece in _BOUNDARY.split(text.strip()):
        if not piece:
            continue
        if parts and (len(parts[-1]) < MIN_SENTENCE_CHARACTERS or _ABBREVIATION.search(parts[-1])):
            parts[-1] += " " + piece
        else:
            parts.append(piece)
    if len(parts) > 1 and len(parts[-1]) < MIN_SENTENCE_CHARACTERS:
        parts[-2:] = [" ".join(parts[-2:])]
    return parts


def is_question(text):
    """True when the speaker asks the listener something. A question inside a quoted message does not count."""
    return text.rstrip().endswith("?")


def count_sentences(text):
    """Sentences as a listener counts them: a message in quotes is one."""
    return len(split_sentences(re.sub('["“][^"”]*["”]?', "quoted message", text)))


def similar(first, second):
    """How alike two texts sound, from 0 to 1, ignoring case and punctuation."""
    first, second = (" ".join(re.sub(r"[^\w\s\u0B80-\u0BFF\u0C00-\u0C7F]", " ", text.casefold()).split())
                     for text in (first, second))
    return SequenceMatcher(None, first, second, autojunk=False).ratio()


_CLAUSE = re.compile(r"(?<=[,;:])\s+")


def opening_clause(sentence):
    """Split a long first sentence at its first pause, because short text is voiced much sooner."""
    for pause in _CLAUSE.finditer(sentence):
        head, rest = sentence[:pause.start()], sentence[pause.end():]
        if min(len(head), len(rest)) >= MIN_SENTENCE_CHARACTERS:
            return [head, rest]
    return [sentence]


class SentenceSplitter:
    """Finds complete sentences in text that is still arriving, by the same rules as split_sentences."""

    def __init__(self):
        self._text = ""

    def feed(self, text):
        self._text += text
        sentences = []
        start = 0
        for boundary in _BOUNDARY.finditer(self._text):
            head = self._text[start:boundary.start()].strip()
            if len(head) >= MIN_SENTENCE_CHARACTERS and not _ABBREVIATION.search(head):
                sentences.append(head)
                start = boundary.end()
        self._text = self._text[start:]
        return sentences

    def rest(self):
        text, self._text = self._text.strip(), ""
        return [text] if text else []


# Speech recognition may return either script in any session language.
_GREETINGS = {
    "hello", "hi", "hey", "hai", "namaste", "namaskar", "namaskaram", "namasthe", "vanakkam",
    "வணக்கம்", "ஹலோ", "ஹாய்", "நமஸ்தே", "நமஸ்காரம்",
    "నమస్తే", "నమస్కారం", "నమస్కారమండి", "హలో", "హాయ్", "వణక్కం",
}
_ADDRESS = {"saakh", "sakh", "sir", "madam", "there", "சாக்", "சார்", "సాఖ్", "సార్", "అండి"}
_TIME_OF_DAY = ("good morning", "good afternoon", "good evening", "காலை வணக்கம்", "மாலை வணக்கம்",
                "శుభోదయం", "శుభ సాయంత్రం")


def is_plain_greeting(text):
    """True only when the whole utterance is a greeting, with no business content."""
    value = "".join(" " if unicodedata.category(c)[0] in "PSZ" else c for c in text.casefold())
    value = " ".join(value.split())
    found = False
    for phrase in _TIME_OF_DAY:
        if phrase in value:
            value, found = value.replace(phrase, " "), True
    words = value.split()
    return (found or any(word in _GREETINGS for word in words)) and all(
        word in _GREETINGS or word in _ADDRESS for word in words)


# Each line carries the AI disclosure in the wording the disclosure check recognizes.
GREETING_REPLY = {
    "en-IN": "Hello! I'm Saakh, your AI business partner. How can I help?",
    "ta-IN": "வணக்கம்! நான் சாக், செயற்கை நுண்ணறிவு வணிகத் துணை. என்ன உதவி வேண்டும்?",
    "te-IN": "నమస్కారం! నేను సాఖ్, కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని. ఏం సహాయం కావాలి?",
}
# A later call in the same session, when the caller stays silent.
RETURNING_GREETING = {
    "en-IN": "Hello again! What would you like to talk about?",
    "ta-IN": "மீண்டும் வணக்கம்! எதைப் பற்றிப் பேசலாம்?",
    "te-IN": "మళ్లీ నమస్కారం! దేని గురించి మాట్లాడదాం?",
}


def begin_opening(state):
    """Remember what the greeting changes, so it can be undone if nobody hears it."""
    state["opening"] = {"introduced": bool(state.get("ai_introduced")), "turn_index": state.get("turn_index", 0),
                        **({"awaiting_name": state["awaiting_name"]} if state.get("awaiting_name") else {})}


def undo_opening(state):
    """The caller spoke first: forget the prepared greeting that was never played."""
    opening = state.pop("opening", None)
    if not opening:
        return
    history = state.get("conversation_history") or []
    if history and history[-1].get("role") == "assistant":
        state["conversation_history"] = history[:-1]
    state["ai_introduced"] = opening["introduced"]
    state["turn_index"] = opening["turn_index"]
    state["awaiting_open_thread"] = False
    state.pop("awaiting_name", None)
    if opening.get("awaiting_name"):
        state["awaiting_name"] = opening["awaiting_name"]
    state.pop("mentioned_at_opening", None)

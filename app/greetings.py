"""The first words of a call. Python writes them, so that a call starts at once and nothing in them is invented."""

from app import context, memory, names, store

FIRST = {
    "en-IN": "Hello, I'm {assistant}, your AI business partner. What's your name?",
    "te-IN": "నమస్కారం, నేను {assistant}, కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని. మీ పేరు ఏంటి?",
    "ta-IN": "வணக்கம், நான் {assistant}, செயற்கை நுண்ணறிவு வணிகத் துணை. உங்க பேர் என்ன?",
}
HELLO = {"en-IN": "Hello {owner}!", "te-IN": "నమస్తే {owner}!", "ta-IN": "வணக்கம் {owner}!"}
HELLO_AGAIN = {"en-IN": "Hello again!", "te-IN": "మళ్లీ నమస్తే!", "ta-IN": "மறுபடியும் வணக்கம்!"}
NAME = {"en-IN": "What's your name?", "te-IN": "మీ పేరు ఏంటి?", "ta-IN": "உங்க பேர் என்ன?"}
OPEN = {"en-IN": "Tell me, what's on your mind today?", "te-IN": "చెప్పండి, ఈరోజు ఏం మాట్లాడదాం?", "ta-IN": "சொல்லுங்க, இன்னைக்கு எதைப் பத்தி பேசலாம்?"}
DUE = {
    "en-IN": "{customer} still has ₹{amount} to pay you.",
    "te-IN": "{customer} నుంచి ఇంకా ₹{amount} రావాలి.",
    "ta-IN": "{customer} கிட்ட இருந்து இன்னும் ₹{amount} வரணும்.",
}
ITEM = {"en-IN": "Still open from last time: {item}", "te-IN": "పోయినసారి మిగిలిన పని: {item}", "ta-IN": "போன தடவை மீதி இருந்த விஷயம்: {item}"}
MAX_ITEM_CHARACTERS = 90


def _speakable(text, language):
    """An item written in another language's script is left for the model, which can translate it."""
    indian = {"en-IN": None, "te-IN": "\u0C00\u0C7F", "ta-IN": "\u0B80\u0BFF"}[language]
    if indian is None:
        return not names.INDIAN.search(text)
    return any(indian[0] <= letter <= indian[1] for letter in text) and names.display(text, language) == text


def useful(founder_id, language, already=()):
    """The one thing most worth saying at the start: an overdue payment, else the first open item that was not said yet."""
    dues = [debt for debt in context.build(founder_id).get("customers_who_owe_us", []) if debt["days_overdue"]]
    lines = [DUE[language].format(customer=names.display(debt["customer"], language), amount=f"{debt['must_pay_us']:,}")
             for debt in dues[:1]]
    for item in memory.open_items(founder_id):
        if len(item) <= MAX_ITEM_CHARACTERS and _speakable(item, language):
            lines.append(ITEM[language].format(item=item.rstrip(" .") + "."))
    return next((line for line in lines if line not in already), None)


def line(founder_id, language, state):
    """The greeting, and the name that the owner's next words should answer with, if it asks for one."""
    prefs = memory.preferences(founder_id)
    if not memory.has_met(founder_id) and not prefs["user_name"] and not state.get("ai_introduced"):
        return FIRST[language].format(assistant=names.assistant(prefs, language)), "user_name"
    owner = names.call_name(prefs, language)
    hello = HELLO[language].format(owner=owner) if owner else HELLO_AGAIN[language]
    said = state.get("mentioned_at_opening", [])
    extra = useful(founder_id, language, said)
    if extra:
        state["mentioned_at_opening"] = [*said, extra][-10:]
    elif not prefs["user_name"]:
        return f"{hello} {NAME[language]}", "user_name"
    return f"{hello} {extra or OPEN[language]}", None

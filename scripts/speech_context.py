"""Short-lived vocabulary and sound-alikes for the local English speech loop."""
from functools import lru_cache
from importlib.resources import files
import json
import re

# Keep Whisper's prompt short and focus on the last question and its options.
COMMON = frozenset("""
    a am an as at be by do he hi i if in is it me my no of on or so to up us we
    about actually again all also and any are ask can could did does else for from get
    good have help here how just know like may more need now one please prefer say
    never not should some tell thank thanks that the their them then there these they think this
    those too want was what when where which who why will with would yes you your
""".split())


def topic_words(history):
    seen = set()
    for message in reversed(history[-4:]):
        # The offered choices are often at the end of a spoken reply.
        for token in reversed(re.findall(r"[^\W\d_]+", message['content'])):
            key = token.casefold()
            if 3 <= len(key) <= 24 and key not in COMMON and key not in seen:
                seen.add(key)
                yield token
                if len(seen) == 12:
                    return


def recognition_hints(name, history):
    hints = name
    for token in topic_words(history):
        if len(hints) + len(token) + 2 > 100:
            break
        if token.casefold() != name.casefold():
            hints += ', ' + token
    return hints


SOUND_KEY = str.maketrans('zɔ', 'sO', 'ˈˌj')


@lru_cache(maxsize=1)
def _pronunciations():
    # Reuse the offline English dictionary installed with Kokoro.
    entries = {}
    for version in ('silver', 'gold'):
        path = files('misaki.data').joinpath(f'us_{version}.json')
        entries.update(json.loads(path.read_text(encoding='utf-8')))
    return entries


def _sound(phrase):
    lexicon = _pronunciations()
    sounds = []
    for word in phrase.casefold().split():
        value = lexicon.get(word) or lexicon.get(word.title())
        if isinstance(value, dict):
            value = value.get('DEFAULT')
        if not value:
            return None
        sounds.append(value)
    # Ignore stress and common variations in voicing, glides and doubled sounds
    # across word boundaries. This is only a suggestion, never a command.
    key = ''.join(sounds).translate(SOUND_KEY)
    key = re.sub('n(?=[ɡk])', 'ŋ', key)
    return re.sub(r'(.)\1+', r'\1', key)


def _spans(text):
    tokens = list(re.finditer(r"\b[^\W\d_]+\b", text))
    for i, token in enumerate(tokens):
        if i + 1 < len(tokens) and text[token.end():tokens[i + 1].start()].isspace():
            yield token.start(), tokens[i + 1].end()
        yield token.span()


def changes_topic(text):
    """Skip old choices for an explicit switch, while keeping references intact."""
    if re.match(r"^(?:new topic|change (?:the )?subject|let['’]s talk about something else)\b", text, re.I):
        return True
    switch = re.match(r"^(?:actually|instead|anyway)[, ]+"
                      r"(?:tell me about|let['’]s (?:talk|chat) about|let['’]s discuss)\s+", text, re.I)
    if not switch:
        return False
    return not re.search(r"\b(it|them|there|that|those|this|these|him|her|their|more|other|my|our)\b",
                         text[switch.end():], re.I)


def possible_reading(history, text):
    """Offer a single unambiguous sound-alike from the last exchange to Qwen."""
    if not history or re.search(r"\b(no|not|never|actually|instead|i mean|meant|correction)\b|n['’]t\b", text, re.I):
        return None
    candidates = {}
    for message in history[-2:]:
        line = message['content']
        for start, end in _spans(line):
            phrase = line[start:end]
            if len(phrase) < 3 or COMMON.intersection(phrase.casefold().split()):
                continue
            sound = _sound(phrase)
            if sound:
                candidates.setdefault(sound, {})[phrase.casefold()] = phrase
    for start, end in _spans(text):
        spoken = text[start:end]
        if len(spoken) < 3 or COMMON.intersection(spoken.casefold().split()):
            continue
        matches = candidates.get(_sound(spoken), {})
        if len(matches) == 1 and spoken.casefold() not in matches:
            return text[:start] + next(iter(matches.values())) + text[end:]
    return None

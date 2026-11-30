"""Live translation: captions (stage 2, 2026-11-29) and spoken translations (stage 3, 2026-11-30); VOICE_AGENT_MODES.md, on the user's word.

While it is on, what the microphone hears is not a conversation with the assistant: the page cuts it at tiny pauses into pieces of about
1.5 to 5 seconds (webui/audio.js SpeechBoundary pieces), and each piece goes to the conversation model as audio, with the last few pieces
as text, the way the measurement asks (tests/translation/measure.py: the same instructions, kept identical by a test). The model writes
the language it heard, what was said and the translation; the panel shows them as captions, and with the voice on each translation
is spoken in the other language (asked for first then, and handed on the moment its line is complete: `say_ready`). Nothing
is stored (other people's words), and the ordinary conversation waits and comes back unchanged.

- Direction per piece: speech in the user's language goes to the other one, anything else to the user's (the model decides from what it
  hears; both languages are named).
- Falling behind: pieces waiting while one is translated are joined and translated as one, so nothing is dropped.
- A conversation model outside the user's own machines and network needs the consent of its own (`translation_consent`): other
  people's speech would go to that provider."""
from __future__ import annotations

import asyncio
import re

CONTEXT_PIECES = 3       # pieces before this one, as text
KEEP = 30                # captions kept in memory
JOIN_AT_MOST = 4         # pieces joined into one when falling behind

# The names the model is given (any case and the usual codes are understood).
LANGUAGES = {'en': 'English', 'es': 'Spanish', 'de': 'German', 'fr': 'French', 'it': 'Italian', 'pt': 'Portuguese', 'ja': 'Japanese',
             'zh': 'Chinese', 'ko': 'Korean', 'ru': 'Russian', 'nl': 'Dutch', 'pl': 'Polish', 'tr': 'Turkish', 'ar': 'Arabic', 'hi': 'Hindi',
             'uk': 'Ukrainian', 'sv': 'Swedish', 'cs': 'Czech', 'el': 'Greek', 'he': 'Hebrew', 'id': 'Indonesian', 'vi': 'Vietnamese', 'th': 'Thai'}
_BY_NAME = {name.casefold(): name for name in LANGUAGES.values()}
_BY_NAME.update({'mandarin': 'Chinese', 'castellano': 'Spanish', 'español': 'Spanish', 'deutsch': 'German', 'français': 'French',
                 'francais': 'French', 'italiano': 'Italian', 'português': 'Portuguese', '日本語': 'Japanese', '中文': 'Chinese'})


def language(value):
    """A language's name from a code or a name in any case ('es', 'spanish', 'Español'), or ''."""
    text = str(value or '').strip()
    if not text:
        return ''
    key = text.casefold()
    if key in LANGUAGES:
        return LANGUAGES[key]
    if key.split('-')[0] in LANGUAGES and len(key) <= 6:
        return LANGUAGES[key.split('-')[0]]
    return _BY_NAME.get(key, '')


def pair(text, mine=''):
    """(the user's language, the other one) from a model's or the panel's wording ("English and Spanish", "to Japanese"), else None.
    With one language named, the user's is `mine`."""
    names = [found for found in (language(part) for part in re.split(r'[\s,;/+&]+|\band\b|\bto\b|\binto\b|\bwith\b', str(text or ''), flags=re.I)) if found]
    unique = list(dict.fromkeys(names))
    if len(unique) >= 2:
        return unique[0], unique[1]
    if len(unique) == 1 and language(mine) and language(mine) != unique[0]:
        return language(mine), unique[0]
    return None


ORDERS = ('heard', 'say')
_LINES = ('HEARD: what was said in this piece, word for word, in its own language', 'SAY: the translation into the other of the two languages')


def system_text(first, second, order='heard'):
    """The interpreter's instructions: word for word those the measurement uses (tests/translation/measure.py system_text). `order`:
    'heard' writes what was heard before the translation (measured 2026-11-29); 'say' writes the translation first, so it can be
    spoken while the rest is still being written (used when translations are spoken; not measured yet)."""
    return (('You are a live interpreter between %s and %s. You hear one short piece of speech at a time (the recording), cut at a pause and often '
            'in the middle of a sentence. Write exactly three lines and nothing else:\nLANGUAGE: the language spoken in this piece\n'
            + '\n'.join(_LINES if order != 'say' else _LINES[::-1]) + '\nSay it the way a '
            'good interpreter speaks: complete, natural, first person, nothing added, nothing explained, never an answer to what was said. Translate '
            'only what is new in this piece, together with what was still open before it; do not repeat what you have already said. If a part cannot '
            'be translated before more is heard (a verb that comes last), leave that part for the next piece; if nothing can be said yet, write '
            '"SAY: ..."') % (first, second))


OVERLAP_NOTE = 'The start of this recording repeats the end of the piece before it, so that words cut in half are heard whole: do not translate them twice.'


def context_text(before, overlap=False):
    """`overlap`: this piece was cut without a pause before it, and begins with the last second of the piece before."""
    if not before:
        return 'This is the first piece.'
    rows = ['Heard: %s\nSaid: %s' % (piece['heard'] or '(unclear)', piece['say'] or '...') for piece in before[-CONTEXT_PIECES:]]
    return 'The pieces before this one:\n' + '\n'.join(rows) + ('\n' + OVERLAP_NOTE if overlap else '')


LINE = re.compile(r'^\W*(language|heard|say)\W*:\s*(.*)$', re.I)


def parse(text):
    """{'language', 'heard', 'say'} from the three lines; '' for what is missing, '' for "..." (nothing to say yet)."""
    found, current = {'language': '', 'heard': '', 'say': ''}, None
    for line in str(text or '').splitlines():
        match = LINE.match(line.strip())
        if match:
            current = match.group(1).lower()
            found[current] = match.group(2).strip().strip('*').strip()
        elif current and line.strip():
            found[current] = (found[current] + ' ' + line.strip()).strip()
    if not found['say'].strip('.… '):
        found['say'] = ''
    return found


def say_ready(text):
    """The translation as soon as its line is finished while the answer is still being written: another of the three lines began
    after it. None until then (and when no SAY line came yet); '' when it says there is nothing to say yet."""
    seen = False
    for line in str(text or '').splitlines():
        match = LINE.match(line.strip())
        if match and seen and match.group(1).lower() != 'say':
            return parse(text)['say']
        if match and match.group(1).lower() == 'say':
            seen = True
    return None


def target(heard_language, mine, theirs):
    """The language a piece is translated into: the other one of the two. Speech not recognised as either goes to the user's."""
    spoken = language(str(heard_language or '').strip().strip('.'))
    return theirs if spoken == mine else mine


SPEAK_AT_LEAST = 2          # a translation shorter than this many words waits for the next one (very short phrases come out off-voice)
SPEAK_WAIT = 1.2            # ...but no longer than this many seconds


class Interpreter:
    """One translation session: its two languages, the pieces waiting and the captions so far (memory only). `voice`: whether the
    translations are spoken as well as shown (then the model writes the translation first: `order`)."""
    def __init__(self, mine, theirs, join=None, voice=False):
        self.mine, self.theirs, self.voice = mine, theirs, bool(voice)
        self.waiting, self.pieces, self.count = [], [], 0
        self.ready = asyncio.Event()
        self.join = join                     # (earlier clips, newest) -> one clip (convo_continuation.whole)
        self.spoken = 0                      # translations handed to the voice
        self.overlaps, self.overlapped = [], False   # per waiting piece: it begins with the end of the one before; the one taken last

    @property
    def order(self):
        return 'say' if self.voice else 'heard'

    def add(self, audio, overlap=False):
        self.waiting.append(audio)
        self.overlaps.append(bool(overlap))
        self.ready.set()

    async def next(self):
        """(one clip to translate, how many pieces it holds): the oldest piece, or all that wait (at most JOIN_AT_MOST) joined."""
        while not self.waiting:
            self.ready.clear()
            await self.ready.wait()
        taken, self.waiting = self.waiting[:JOIN_AT_MOST], self.waiting[JOIN_AT_MOST:]
        flags, self.overlaps = self.overlaps[:len(taken)], self.overlaps[len(taken):]
        self.overlapped = bool(flags and flags[0])
        if len(taken) == 1 or self.join is None:
            for extra, flag in list(zip(taken[1:], flags[1:]))[::-1]:
                self.waiting.insert(0, extra)            # (nothing to join with: one at a time)
                self.overlaps.insert(0, flag)
            return taken[0], 1
        return self.join(taken[:-1], taken[-1]), len(taken)

    def keep(self, piece):
        self.count += 1
        piece = {**piece, 'seq': self.count}
        self.pieces.append(piece)
        del self.pieces[:-KEEP]
        return piece

    def request_system(self, late_mark):
        """The system text of one piece's request: the instructions, then (after Convo's late mark, so the gateway puts it in front of the
        recording) the pieces before it."""
        return system_text(self.mine, self.theirs, self.order) + late_mark + context_text(self.pieces, self.overlapped) + '\nInterpret this piece:'

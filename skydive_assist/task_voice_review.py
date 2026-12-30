"""Conservative binding between a model proposal and actual heard user words.

The provider cannot grant authority. This gate rejects unsupported intent,
unrelated literal values, stale transcripts, and model-only instructions.
The user must still review actual text and authorize the real target scope.
"""
import re
from dataclasses import dataclass

_INTENTS={"open_notepad","open_chrome","notepad_draft","chrome_search","save_notepad","navigate_selected_app"}
_NOTE=("notepad","note pad","नोटपैड","नोट पैड")
_CHROME=("chrome","क्रोम")
_OPEN=("open","launch","start","kholo","khol","kholna","खोल","खोलो","खोलना")
_DRAFT=("write","type","draft","likh","likho","likhna","लिख","लिखो","लिखना","टाइप")
_SEARCH=("search","find","google","सर्च","खोज","ढूंढ")

def _normalize(value):
    return " ".join(value.casefold().split())

def _contains_word(text,words):
    return any(re.search(r"(?<!\w)"+re.escape(word)+r"(?!\w)",text)
               for word in words)

def match_task_to_transcript(intent,objective,transcript,selected_app=None):
    if (type(intent) is not str or intent not in _INTENTS
            or type(objective) is not str or type(transcript) is not str
            or not transcript.strip() or len(transcript)>1000 or len(objective)>1000
            or any(not c.isprintable() and c not in "\n\t" for c in objective+transcript)):
        return False
    heard=_normalize(transcript)
    literal=_normalize(objective)
    if intent=="navigate_selected_app":
        return selected_app=="general-agent" and bool(literal) and literal==heard
    note=_contains_word(heard,_NOTE)
    chrome=_contains_word(heard,_CHROME)
    if intent=="open_notepad":
        return not literal and note and _contains_word(heard,_OPEN)
    if intent=="open_chrome":
        return not literal and chrome and _contains_word(heard,_OPEN)
    if intent=="save_notepad":
        return not literal and selected_app=="notepad" and _contains_word(heard,("save","सेव","सहेज","सहेजो"))
    # A proposal cannot invent unrelated typed content or a search query.
    # Require a literal substring of the current observed user transcript,
    # and a supported action indicated by those words.
    if not literal or literal not in heard:
        return False
    if intent=="notepad_draft":
        return (note or selected_app=="notepad") and _contains_word(heard,_DRAFT)
    return _contains_word(heard,_SEARCH)

@dataclass(frozen=True)
class PendingVoiceTask:
    lease: object
    request: object
    heard_revision: int
    voice_revision: int

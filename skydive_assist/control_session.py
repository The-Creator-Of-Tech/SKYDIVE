"""Local opt-in capability gate for a deliberate voice-control session.

Only trusted local UI/controller code may create grants, admit a sealed speech
turn, claim a permit or return native evidence. A planner can propose an
operation, never create a grant/permit/evidence. This is NOT a replacement for
fresh native target/provenance, ordinary-token, password, isolated-profile,
workspace/no-overwrite or postcondition checks in the existing brokers.
Passing a permit to a worker means that worker must also check the supplied
cancel event at the last native dispatch gate. No ambient speech, stale task,
model output or old screenshot grants authority.
"""
from dataclasses import dataclass, field
from hashlib import sha256
from ipaddress import ip_address
import ntpath
import math
import re
import secrets
import threading
import time
import unicodedata
from pathlib import PureWindowsPath, PurePosixPath
from urllib.parse import parse_qs, urlsplit

from .session import Rejected
from .workspace_output import validate_parts, validate_text, WorkspaceEvidence

APPS = frozenset({"chrome", "notepad"})
KINDS = frozenset({"launch", "search", "open_link", "back", "summarize", "draft", "save", "direct_save", "structural", "switch"})
STRUCTURAL = frozenset({"scroll", "expand", "collapse", "focus", "wait"})
# This extra operation is available only through the separate selected-app
# semantic broker, never through the generic browser/document permit lane.
SELECTED_STRUCTURAL = STRUCTURAL | {"select"}
MAX_COMMANDS = 20
MAX_ACTIONS = 64
MAX_TTL = 1800
MAX_OBSERVATION_AGE = 10.0
MAX_TEXT = 16_000
MAX_TRANSCRIPT = 1000
MAX_QUERY = 300
REPLY_SECONDS = 10
REPLY_PHRASES = frozenset({"what do you see", "what is visible", "explain this screen",
                           "describe this screen", "explain this page", "describe this page"})


@dataclass(frozen=True)
class ControlCommand:
    epoch: int
    voice_revision: int
    command_revision: int
    transcript: str = field(repr=False)
    issued_at: float
    token: str = field(repr=False)
    cancel: threading.Event = field(repr=False, compare=False)
    # A direct public search utterance is restricted to that exact query and
    # Chrome only, even if its literal query text mentions other operations.
    search_query: str | None = field(default=None, repr=False)
    read_only: bool = False
    ordinal_only: bool = False
    reference_only: bool = False
    teaching_only: bool = False
    back_only: bool = False
    follow_up: bool = False
    output_name: str | None = field(default=None,repr=False)
    requested_rank: int | None = None
    direct_app: str | None = None
    direct_app_mode: str | None = None
    save_only: bool = False
    summary_save: bool = False
    direct_file_save: bool = False
    selected_switch_alias: str | None = None
    selected_summary_only: bool = False
    combined_summary_save: bool = False
    compare_retained_only: bool = False
    compound_research: bool = False
    compound_topic: str | None = field(default=None,repr=False)
    compound_source_count: int = 0
    compound_compare: bool = False
    subject_criteria: tuple[str,...] = field(default=(),repr=False)
    subject_constraints: tuple = field(default=(),repr=False)
    subject_target_count: int = 0
    subject_recommendation_count: int | None = None


@dataclass(frozen=True)
class ReviewedSequencePermit:
    """One original sealed turn, one locally reviewed immutable sequence."""
    commands: tuple[str,...] = field(repr=False)
    kinds: tuple[str,...]
    voice_revision: int
    command_revision: int
    token: str = field(repr=False)
    cancel: threading.Event = field(repr=False,compare=False)


@dataclass(frozen=True)
class SelectedTargetGrant:
    """Exact locally reviewed known-app window and retained frame hashes."""
    alias: str
    identity: object = field(repr=False)
    state_digest: str = field(repr=False)
    png_sha256: str = field(repr=False)


@dataclass(frozen=True)
class SelectedSummarySaveEvidence:
    """Trusted fresh native source observation; never model-provided."""
    observation: object = field(repr=False)


@dataclass(frozen=True)
class _CombinedSummarySnapshot:
    token: str = field(repr=False)
    records: tuple = field(repr=False)
    active_alias: str
    text: str = field(repr=False)
    digest: str = field(repr=False)
    active_captured_at: float


@dataclass(frozen=True)
class RetainedComparisonSource:
    alias: str
    text: str = field(repr=False)
    sha256: str = field(repr=False)


@dataclass(frozen=True)
class RetainedComparisonRequest:
    sources: tuple[RetainedComparisonSource,...] = field(repr=False)
    token: str = field(repr=False)
    active_alias: str
    reserved_at: float
    cancel: threading.Event = field(repr=False,compare=False)


@dataclass(frozen=True)
class RetainedComparisonResult:
    aliases: tuple[str,...]
    comparison: str = field(repr=False)
    uncertainty: str = field(repr=False)


@dataclass(frozen=True)
class ResearchComparisonSource:
    source_id: str
    text: str = field(repr=False)
    sha256: str = field(repr=False)


@dataclass(frozen=True)
class ResearchComparisonRequest:
    topic: str = field(repr=False)
    sources: tuple[ResearchComparisonSource,...] = field(repr=False)
    token: str = field(repr=False)
    current_url: str = field(repr=False)
    reserved_at: float
    epoch: int
    cancel: threading.Event = field(repr=False,compare=False)


@dataclass(frozen=True)
class ResearchComparisonResult:
    source_ids: tuple[str,...]
    comparison: str = field(repr=False)
    uncertainty: str = field(repr=False)
    recommended_source_id: str | None
    reason: str = field(repr=False)


def _research_source_references_valid(text,source_ids):
    """Only explicit singular canonical retained-source references.

    Free-form numeric facts are allowed, but model-generated citation
    shorthand, URLs, invented source labels and ambiguous numeric lists are
    not. Structured IDs are still independently checked by the caller.
    """
    if type(text) is not str or type(source_ids) is not tuple:return False
    # Validate normalized citation syntax only. The accepted model text and
    # its eventual exact UTF-8 report bytes are never transformed.
    text=unicodedata.normalize("NFKC",text)
    if any(unicodedata.category(ch)=="Cf" or (unicodedata.category(ch)=="Cc" and ch not in "\r\n\t") for ch in text):return False
    if re.search(r"(?:https?\s*:|www\.|ftp\s*:|mailto\s*:|\]\s*\(|\b(?:[a-z0-9-]+\.)+(?:com|org|net|edu|gov|io|in|co)\b)",text,re.I):return False
    number_words=(r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
                  r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|"
                  r"first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth")
    roman=r"(?:i{1,3}|iv|v(?:i{1,3})?|ix|x(?:i{1,3}|iv|v(?:i{1,3})?|ix)?|xx|l|c|d|m|(?-i:[IVXLCDM]+))"
    numeric=rf"(?:\d+(?:st|nd|rd|th)?|{number_words}|{roman})"
    if re.search(rf"\[\s*#?\s*{numeric}\b",text,re.I):return False
    # Every occurrence of the reserved citation vocabulary must be an
    # exact singular canonical label followed by its approved integer.
    # This deliberately excludes generic 'source material' in model analysis;
    # authors can use document, text or summary instead. Match before digits
    # and underscores as well, without treating 'resource' as a label.
    for match in re.finditer(r"(?<!\w)(?:sources?|references?|refs?|citations?)(?![^\W\d_])",text,re.I):
        if match.group(0).casefold()!="source":return False
        identifier=re.match(r" [1-9]\d*(?!\w)",text[match.end():])
        if identifier is None or "source"+identifier.group(0) not in source_ids:return False
        tail=text[match.end()+identifier.end():]
        if re.match(rf"(?:\s*[,/;:.&–—-]\s*|\s+(?:and|or|to|through|versus|vs\.?|plus)\s+)#?\s*{numeric}\b",tail,re.I):return False
    return True


@dataclass(frozen=True)
class SelectedSwitchPermit:
    """One exact locally reserved selected-window switch; never app launch."""
    epoch: int
    sequence: int
    source_alias: str
    destination_alias: str
    source_identity: object = field(repr=False)
    destination_identity: object = field(repr=False)
    token: str = field(repr=False)
    cancel: threading.Event = field(repr=False,compare=False)
    reserved_at: float | None = None


@dataclass(frozen=True)
class DirectSaveEvidence:
    """Exact pinned workspace adapter identity plus its actual native receipt."""
    identity_key: str = field(repr=False)
    result: WorkspaceEvidence = field(repr=False)
    source_observation: object = field(default=None,repr=False)


@dataclass(frozen=True)
class ContinuationOffer:
    """One exact local successful addressed-turn reply window, not authority."""
    epoch: int
    receipt_sequence: int
    identity_key: str = field(repr=False)
    source_url: str = field(repr=False)
    issued_at: float
    expires: float
    token: str = field(repr=False)


@dataclass(frozen=True)
class BackEvidence:
    """Fresh actual current browser observation, never a model URL."""
    identity_key: str
    revision: str
    source_url: str = field(repr=False)
    captured_at: float


@dataclass(frozen=True)
class OrganicResult:
    """One native-verified organic group, no model-supplied rank."""
    ordinal: int
    group_id: str
    link_id: str
    title: str = field(repr=False)
    url: str = field(repr=False)


@dataclass(frozen=True)
class OrganicRankEvidence:
    """Actual ordered, complete approved native organic prefix."""
    identity_key: str
    revision: str
    source_url: str = field(repr=False)
    captured_at: float
    groups: tuple[OrganicResult,...] = field(repr=False)


@dataclass(frozen=True)
class VisibleLink:
    """Exact current local browser observation, not a planner supplied URL."""
    identity_key: str
    revision: str
    source_url: str = field(repr=False)
    captured_at: float
    ordinal: int
    title: str = field(repr=False)
    url: str = field(repr=False)
    # Position among generic hyperlinks is NOT a verified search-result rank.
    # Local browser adapter must independently verify actual result grouping.
    result_rank_verified: bool = False


@dataclass(frozen=True)
class ActionPermit:
    epoch: int
    sequence: int
    kind: str
    app: str
    value: str = field(repr=False)
    url: str = field(repr=False)
    title: str = field(repr=False)
    ordinal: int
    observed_revision: str
    expected_identity: str
    expected_source: str = field(repr=False)
    token: str = field(repr=False)
    cancel: threading.Event = field(repr=False, compare=False)


@dataclass(frozen=True)
class ActionEvidence:
    """Trusted local adapter report; never deserialize a model into this type.

    verified must be true only after the independent native/readback gate. A
    content digest authenticates text identity, NOT truth of a model summary.
    A summary is a source-bound local draft, not independently verified facts.
    """
    kind: str
    app: str
    identity_key: str
    verified: bool
    url: str = field(default="",repr=False)
    query: str = field(default="",repr=False)
    text: str = field(default="", repr=False)
    sha256: str = ""
    path: str = field(default="",repr=False)
    source_url: str = field(default="",repr=False)
    blank: bool = False
    browser_engine: str = ""

    def __post_init__(self):
        if self.app=="chrome" and self.browser_engine=="":object.__setattr__(self,"browser_engine","chrome")


@dataclass(frozen=True)
class ControlReceipt:
    kind: str
    app: str
    sequence: int
    verified: bool


def _plain(value, limit, *, empty=False, multiline=False):
    return (type(value) is str and len(value) <= limit and
            (empty or bool(value.strip())) and
            all(c.isprintable() or (multiline and c in "\r\n\t") for c in value))


def _norm(text):
    return " ".join(text.casefold().split())


def _selected_switch_request(text):
    n=_norm(_addressed_text(text)).strip(" .!")
    n=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",n)
    match=re.fullmatch(r"(?:switch to|return to)\s+(?:the\s+)?(current window|pinned window(?: (?:[123]|one|two|three))?)",n)
    if match is None:return None
    alias=match.group(1)
    # Exact spoken numerals are canonical aliases, not rank guesses. The
    # requested alias must still exist in the immutable local grant set.
    for word,number in (("one","1"),("two","2"),("three","3")):
        if alias=="pinned window "+word:return "pinned window "+number
    return alias


def _validate_selected_pair(grants,active):
    from .agent_session import _identity
    if type(grants) is not tuple or not 2<=len(grants)<=4:return False
    expected={"current window"} | ({"pinned window"} if len(grants)==2 else
                                  {f"pinned window {index}" for index in range(1,len(grants))})
    aliases=set();handles=set()
    for grant in grants:
        if (type(grant) is not SelectedTargetGrant or type(grant.alias) is not str or grant.alias not in expected or
                grant.alias in aliases or not _identity(grant.identity) or grant.identity.hwnd in handles or
                ntpath.basename(grant.identity.executable).casefold() not in {"mspaint.exe","calc.exe","calculatorapp.exe","notepad.exe"} or
                type(grant.state_digest) is not str or re.fullmatch(r"[0-9a-f]{64}",grant.state_digest) is None or
                type(grant.png_sha256) is not str or re.fullmatch(r"[0-9a-f]{64}",grant.png_sha256) is None):
            return False
        exe=PureWindowsPath(grant.identity.executable)
        if not exe.is_absolute() or re.fullmatch(r"[A-Za-z]:",exe.drive) is None or ".." in exe.parts:
            return False
        aliases.add(grant.alias);handles.add(grant.identity.hwnd)
    return aliases==expected and type(active) is str and active in aliases


def _valid_selected_summary_source(grant):
    from .agent_session import _identity
    if (type(grant) is not SelectedTargetGrant or grant.alias!="current window" or
            not _identity(grant.identity) or
            ntpath.basename(grant.identity.executable).casefold() not in {"mspaint.exe","calc.exe","calculatorapp.exe","notepad.exe"} or
            type(grant.state_digest) is not str or re.fullmatch(r"[0-9a-f]{64}",grant.state_digest) is None or
            type(grant.png_sha256) is not str or re.fullmatch(r"[0-9a-f]{64}",grant.png_sha256) is None):
        return False
    exe=PureWindowsPath(grant.identity.executable)
    return exe.is_absolute() and re.fullmatch(r"[A-Za-z]:",exe.drive) is not None and ".." not in exe.parts


def _reviewed_app_name(identity):
    """Known local native identity only; executable basename is not a grant."""
    from .agent_session import _identity
    if not _identity(identity):return None
    exe=PureWindowsPath(identity.executable)
    if not exe.is_absolute() or re.fullmatch(r"[A-Za-z]:",exe.drive) is None or ".." in exe.parts:return None
    return {"mspaint.exe":"paint","calc.exe":"calculator","calculatorapp.exe":"calculator","notepad.exe":"notepad"}.get(exe.name.casefold())


def _selected_summary_request(text):
    n=_norm(_addressed_text(text)).strip(" .!")
    n=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",n)
    return bool(re.fullmatch(r"summarize (?:this visible content|the visible content|this screen|the current screen|this selected app)",n))


_FILENAME=r"(?P<stem>[A-Za-z0-9][A-Za-z0-9_-]*(?: [A-Za-z0-9][A-Za-z0-9_-]*)*)(?:\.txt| dot txt)"


def _named_summary(text):
    """One complete direct positive save-summary/current-summary filename."""
    value=_addressed_text(text).strip()
    if any(ch in value for ch in "\r\n\t"):
        return None
    value=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",value,flags=re.I)
    # The optional 'it' / plain 'save as' still requires a retained actual
    # source-bound summary in the scope, checked independently at admission.
    pattern=(r"save\s+(?:(?:this|that|the|current|actual|page)\s+)*(?:summary\s+|it\s+)?"
             r"(?:in\s+notepad\s+)?(?:as|to|into)\s+"+_FILENAME+r"(?:\s+in\s+notepad)?[.!]?")
    m=re.fullmatch(pattern,value,re.I)
    if m is None:
        m=re.fullmatch(r"(?:(?:iska|is page ka|ye|yeh|uska)\s+)?summary\s+(?:notepad\s+(?:mein|me)\s+)?"
                       +_FILENAME+r"\s+(?:naam se\s+)?save\s+(?:karo|kar do)[.!]?",value,re.I)
    if m is None:return None
    return _validated_filename(m.group("stem"))


def _validated_filename(stem):
    if (not 1<=len(stem)<=80 or _word(_norm(stem),("and","then","aur","phir","open","launch","delete","remove",
            "send","save","search","click","type","write","draft","pay","purchase","publish","post","login",
            "overwrite","switch","stop","cancel","not","never","kholo","likho","bhejo","hatado","karo"))):
        return None
    name=stem+".txt"
    try:validate_parts((name,),"text")
    except (Rejected,ValueError):return None
    return name


def _direct_named_summary(text):
    """Exact explicitly addressed direct-file mode, never ordinary Save As."""
    value=_addressed_text(text).strip()
    if any(ch in value for ch in "\r\n\t"):
        return None
    value=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",value,flags=re.I)
    match=re.fullmatch(r"save\s+(?:(?:this|that|the|current|actual|page)\s+)*summary\s+directly\s+as\s+"+
                       _FILENAME+r"[.!]?",value,re.I)
    return _validated_filename(match.group("stem")) if match is not None else None


def _combined_named_summary(text):
    """Exact local snapshot export; no model aggregation or inferred source set."""
    value=_addressed_text(text).strip()
    if any(ch in value for ch in "\r\n\t"):return None
    value=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",value,flags=re.I)
    match=re.fullmatch(r"save\s+combined\s+retained\s+summaries\s+directly\s+as\s+"+_FILENAME+r"[.!]?",value,re.I)
    return _validated_filename(match.group("stem")) if match is not None else None


def _compare_retained_request(text):
    if not _plain(text,MAX_TRANSCRIPT,multiline=True):return False
    n=_norm(_addressed_text(text)).strip(" .!")
    n=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",n)
    return n in ("compare retained summaries","compare all retained summaries")


def _subject_criteria(text):
    """Exact reviewed canonical decision criteria, never inferred at native gate."""
    if not _plain(text,MAX_TRANSCRIPT) or _private_text(text):return ()
    match=re.search(r" and evaluate subjects by criteria: (.+?) and save (?:a )?summary directly as ",
                    _addressed_text(text),re.I)
    if match is None:return ()
    criteria_part=re.split(r" with (?:target subjects|recommendations|eligibility): ",match.group(1),maxsplit=1,flags=re.I)[0]
    values=tuple(item.strip() for item in criteria_part.split("|"))
    if (not 1<=len(values)<=8 or any(not _plain(item,80) or _private_text(item) or
            re.search(r"[;<>\\]|https?://|\b(?:and save|send|delete|execute|publish|upload|purchase|buy|pay|login|sign in|password|secret|token|private|confidential)\b",item,re.I)
            for item in values) or len(set(map(_norm,values)))!=len(values)):
        return ()
    return values


def _subject_target_count(text):
    """Separate exact target subject cardinality; never a source budget."""
    if type(text) is not str:return None
    if " with target subjects:" not in text.casefold():return 0
    if text.casefold().count(" with target subjects:")!=1 or not _subject_criteria(text):return None
    match=re.search(r" with target subjects: ([1-4])(?= with recommendations: | with eligibility: | and save (?:a )?summary directly as )",text,re.I)
    return int(match.group(1)) if match else None


def _subject_recommendation_count(text):
    """Exact locally reviewed winner count; None means legacy unspecified, -1 invalid."""
    if type(text) is not str:return -1
    if " with recommendations:" not in text.casefold():return None
    if text.casefold().count(" with recommendations:")!=1 or not _subject_criteria(text):return -1
    match=re.search(r" with recommendations: ([01])(?= with eligibility: | and save (?:a )?summary directly as )",text,re.I)
    return int(match.group(1)) if match else -1


def _subject_constraints(text):
    """Exact reviewed typed requirement clause, independent of model output."""
    if type(text) is not str:return None
    if " with eligibility:" not in text.casefold():return ()
    criteria=_subject_criteria(text)
    if not criteria:return None
    match=re.search(r" with eligibility: (.+?) and save (?:a )?summary directly as ",text,re.I)
    if match is None or text.casefold().count(" with eligibility:")!=1:return None
    from .subject_eligibility import EligibilityConstraint,validated_constraints
    try:
        values=[]
        for entry in match.group(1).split(" | "):
            fields=entry.split("~")
            if len(fields)!=5 or any(field!=field.strip() or _private_text(field) for field in fields):raise ValueError
            if any(re.search(r"[|~<>;\\]|https?://| and save ",field,re.I) for field in fields):raise ValueError
            values.append(EligibilityConstraint(*fields))
        return validated_constraints(tuple(values),criteria) if values else None
    except (ValueError,TypeError,Rejected):return None


def format_subject_constraints(constraints,criteria):
    """Deterministically encode reviewed predicates in the exact local request."""
    from .subject_eligibility import validated_constraints
    validated_constraints(constraints,criteria)
    if not constraints:return ""
    parts=[]
    for c in constraints:
        fields=(c.criterion_id,c.strength,c.relation,c.value,c.unit)
        if any(_private_text(f) or re.search(r"[|~<>;\\]|https?://| and save ",f,re.I) for f in fields):
            raise Rejected("Invalid exact reviewed requirement value.")
        parts.append("~".join(fields))
    return " with eligibility: "+" | ".join(parts)


def _compound_request(text):
    """Exact user-spoken public topic, 2/3 sources and new output leaf."""
    if not _plain(text,MAX_TRANSCRIPT,multiline=True) or "?" in text or any(ch in text for ch in "\r\n\t"):
        return None
    value=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",_addressed_text(text).strip(),flags=re.I)
    if " and evaluate subjects by criteria:" in value.casefold():
        if not _subject_criteria(text) or _subject_constraints(text) is None or _subject_target_count(text) is None or _subject_recommendation_count(text)==-1:return None
        value=re.sub(r" and evaluate subjects by criteria: .+?(?= and save (?:a )?summary directly as )",
                     " and compare them and recommend one source",value,count=1,flags=re.I)
    match=re.fullmatch(r"(?:research|find public information about|look for public information about|look up)\s+(?P<topic>.+?)(?:\s+using\s+(?P<count>two|three|2|3)\s+sources)?"
                       r"(?P<compare>\s+and\s+compare\s+(?:them|the sources)\s+and\s+recommend\s+(?:one|the best)\s+source)?"
                       r"\s+and\s+save\s+(?:a\s+)?summary\s+directly\s+as\s+"+_FILENAME+r"[.!]?",value,re.I)
    if match is None:return None
    topic=match.group("topic").strip();leaf=_validated_filename(match.group("stem"))
    # No unsupported count or embedded objective, even if presented as a
    # research topic. Harmless educational phrases remain literal queries.
    if (leaf is None or not _public_query(topic) or _private_text(text) or
            _word(_norm(topic),("my","our","mine","ours","mera","meri","mere","humare","हमारे","मेरा","मेरी","मेरे")) or
            _word(_norm(topic),("clipboard","inbox","browser history","saved passwords","confidential files","private records","disk contents","downloads folder")) or
            re.search(r"\b(?:[a-z]\s+drive|hard drive contents?|disk contents?|(?:desktop|downloads|documents)\s+folder|(?:internal|private|confidential)\s+(?:company\s+)?records|(?:private|personal|internal)\s+account details)\b",topic,re.I) or
            re.search(r"\b(?:local (?:files?|disk|drive|folders?|storage)|files? (?:in|on|from) (?:my |the )?(?:downloads|desktop|documents|folders?)|"
                      r"(?:contents?|data) (?:of|from|on) (?:my |the )?(?:local disk|local drive|local storage|hard drive)|"
                      r"my (?:downloads|laptop|computer|folders?|files?|documents?|desktop|device|(?:private )?medical records?|email inbox|inbox|browser history|saved passwords?|company confidential files?|confidential files?|clipboard)|"
                      r"(?:private|confidential) (?:files?|medical records?|documents?|data)|(?:on )?this (?:device|computer|laptop)|(?:on )?my (?:device|computer|laptop))\b",topic,re.I) or
            re.search(r"\busing\s+.+\s+sources\b",topic,re.I) or
            ";" in topic or re.search(r"\bthen\b",topic,re.I) or
            re.search(r"(?:\b(?:and(?:\s+then)?|then|aur|phir|और|फिर)\s+|[;,]\s*)(?:please\s+)?(?:open(?![ -]+source\b)|launch|start|close|switch|return|save|write|send|delete|publish|buy|pay|click|search|find|google|summarize|upload|download|log\s+in|login|sign\s+in|copy|paste|type|edit|move|remove|capture|share|compare|recommend|explain|show|install|run|execute|email|message|transfer|purchase|book)\b",topic,re.I)):
        return None
    return topic,3 if (match.group("count") or "two").casefold() in ("three","3") else 2,leaf,match.group("compare") is not None


def _compound_like(text):
    """Malformed compound utterances must never fall into ordinary search."""
    if type(text) is not str:return False
    n=_norm(_addressed_text(text))
    n=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",n)
    return bool(re.match(r"^(?:research|find public information about|look for public information about|look up)\b",n) and
                (n.startswith("research ") or re.search(r"\b(?:using\s+.+?\s+sources|and\s+save|save\s+(?:a\s+)?summary\s+directly)\b",n)))


def _save_word(text):
    return _word(_norm(text),("save","सेव","सहेज","सहेजो"))


def _fixed_save_intent(text):
    """Whole fixed-file save intent; no inferred modifiers or destinations.

    Return (summary, explicit known folder) or None. Only the current summary
    or the legacy exact user-literal write-and-save lane can use this grammar.
    The actual selected local path remains authoritative and independently
    pinned. Known folder words are equality checks, never directory grants.
    """
    n=_norm(_addressed_text(text)).strip(" .!")
    n=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",n)
    location=r"(?P<folder>desktop|downloads|documents)"
    where=r"(?:\s+(?:on|at|to|into|under|in)\s+(?:(?:my|the)\s+)?"+location+r")?"
    m=re.fullmatch(r"save\s+(?:(?:this|that|the|current|actual|page)\s+)*(?:summary|it)"
                   r"(?:\s+in\s+notepad)?"+where,n)
    if m is not None:return True,m.group("folder")
    m=re.fullmatch(r"(?:write|type)\s+(?:(?:this|that|the|current|actual|page)\s+)*summary"
                   r"(?:\s+in\s+notepad)?\s+and\s+save"+where,n)
    if m is not None:return True,m.group("folder")
    m=re.fullmatch(r"(?:(?:iska|is page ka|ye|yeh|uska)\s+)?summary(?:\s+ko)?"
                   r"(?:\s+notepad\s+(?:mein|me)(?:\s+likh\s+kar)?)?"
                   r"(?:\s+"+location+r"\s+(?:par|mein|me))?\s+save\s+(?:karo|kar do)",n)
    if m is not None:return True,m.group("folder")
    if re.fullmatch(r"(?:इसका|यह|इस पेज का)?\s*(?:सारांश|समरी)\s*(?:सेव करो|सेव कर दो|सहेजो)",n):return True,None
    if n=="save notepad":return False,None
    # Legacy direct literal form; not a permissive summary-save fallback.
    m=re.fullmatch(r"(?:write|type|draft)\s+([a-z0-9][a-z0-9 _,-]{0,199})\s+and\s+save",n)
    if m is not None and not _word(m.group(1),("summary","notepad","desktop","downloads","documents","usb",
                                               "drive","folder","file","path","on","at","under","to","into","in",
                                               "open","launch","search","delete","send","click","and","then","aur","phir")):
        return False,None
    return None


def _rank_request(text):
    """Whole addressed rank only; ordinal words inside titles never suffice."""
    value=_norm(_addressed_text(text)).strip(" .!")
    value=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",value)
    aliases={1:("first","1st","pehla","pehli","पहला","पहली"),2:("second","2nd","dusra","doosra","दूसरा","दूसरी"),
             3:("third","3rd","teesra","तीसरा"),4:("fourth","4th","चौथा"),5:("fifth","5th","पाँचवाँ")}
    for rank,words in aliases.items():
        term="(?:"+"|".join(map(re.escape,words))+f"|{rank})"
        if re.fullmatch(r"(?:open|click)\s+(?:the\s+)?"+term+r"\s+(?:(?:visible|organic|relevant)\s+){0,2}(?:result|link)",value):return rank
        if re.fullmatch(term+r"\s+(?:(?:visible|organic|relevant)\s+){0,2}(?:result|link|wala|waala|वाला|रिजल्ट)\s+(?:kholo|khol do|open karo|click karo|खोलो|खोल दो)",value):return rank
    return None


def _browser_app_words(browser_engine):
    generic=("browser","ब्राउज़र")
    return (("edge","microsoft edge","एज","माइक्रोसॉफ्ट एज") if browser_engine=="edge" else ("chrome","google chrome","क्रोम"))+generic


def _explicit_browser_engines(text):
    """Local routing qualifiers, not a browser-topic keyword blacklist.

    An explicitly requested engine in a command clause (including Hinglish
    location grammar) cannot disappear in model canonicalization. An ordinary
    public topic such as `Search for Chrome extensions` contains no engine
    qualifier. Ambiguous multi-engine routing is intentionally not resolved.
    """
    if type(text) is not str:return frozenset()
    heard=_norm(_addressed_text(text))
    brands={"chrome":r"(?:google\s+)?chrome(?:\s+browser)?|क्रोम|गूगल\s+क्रोम",
            "edge":r"(?:microsoft\s+|ms\s+)?edge(?:\s+browser)?|(?:माइक्रोसॉफ्ट\s+)?एज",
            "brave":r"brave(?:\s+browser)?|ब्रेव",
            "firefox":r"(?:mozilla\s+)?firefox(?:\s+browser)?|फायरफॉक्स",
            "opera":r"opera(?:\s+(?:gx|browser))?|ओपेरा",
            "vivaldi":r"vivaldi(?:\s+browser)?|विवाल्डी",
            "safari":r"(?:apple\s+)?safari(?:\s+browser)?|सफारी",
            "chromium":r"chromium(?:\s+browser)?|क्रोमियम",
            "arc":r"arc\s+browser",
            "tor":r"tor\s+browser",
            "duckduckgo":r"duckduckgo\s+browser"}
    action=r"(?:search|find|google|research|browse|look\s+(?:up|for)|open|click|summarize|explain|खोजो|खोज|सर्च|ढूंढो|ढूँढो|खोलो|dhundo|dhundho|khojo|khoj)"
    clause=r"(?:^|[;,.:!?]\s*|\b(?:and(?:\s+then)?|then|aur|phir|और|फिर)\s+)"
    politeness=r"(?:(?:please|kindly|now|ab|actually|कृपया|अब)\s+)*(?:(?:could|can|would|will)\s+you\s+(?:please\s+)?|i\s+(?:want|need|would\s+like)\s+(?:you\s+)?to\s+|(?:mujhe|mere\s+liye)\s+)?"
    found=set()
    for engine,aliases in brands.items():
        # Explicit application verbs, in either order. Clause anchoring
        # avoids interpreting 'search how to open Chrome' as a launch.
        name=r"(?<!\w)(?:"+aliases+r")(?=$|[\s.,!?;:])"
        lead=clause+politeness+r"(?:open|launch|start|use|switch\s+to|return\s+to|go\s+back\s+to)\s+(?:(?:the|my|our)\s+)?"+name
        after=name+r"\s+(?:kholo|khol\s+do|open\s+karo|switch\s+karo|wapas\s+jao|waapas\s+jao|खोलो|खोल\s+दो|वापस\s+जाओ)(?=$|[\s.,!?;:])"
        # English explicit location phrase attached to an operation, e.g.
        # Search Python on Chrome; Hinglish 'Chrome mein Python search karo'.
        location=r"(?:\b"+action+r"\b.{0,350}?\b(?:on|in|using|via|through|with)\s+(?:(?:the|my|our)\s+)?"+name+r"|"+name+r"\s+(?:mein|me|main|par|pe|में|पर|पे)\s+.{0,350}?"+action+r"(?=$|[\s.,!?;:])|"+clause+politeness+r"(?:using|via|through|in|on)\s+(?:(?:the|my|our)\s+)?"+name+r".{0,350}?"+action+r"(?=$|[\s.,!?;:]))"
        direct_prefix=clause+politeness+name+r"\s+(?:search|find|google|look\s+(?:for|up)|सर्च|खोजो|khojo)(?=$|[\s.,!?;:])"
        if any(re.search(pattern,heard) for pattern in (lead,after,location,direct_prefix)):found.add(engine)
    if found:
        # Explicit alternatives do not silently choose one of two engines.
        names=r"(?:"+"|".join("(?:"+a+")" for a in brands.values())+r")"
        for engine,aliases in brands.items():
            pair=r"(?<!\w)(?:(?:"+aliases+r")\s+(?:or|and|ya|या|aur|और)\s+"+names+r"|"+names+r"\s+(?:or|and|ya|या|aur|और)\s+(?:"+aliases+r"))(?=$|[\s.,!?;:])"
            if re.search(pair,heard):found.add(engine)
    return frozenset(found)


def _browser_engine_compatible(text,browser_engine):
    requested=_explicit_browser_engines(text)
    return not requested or requested==frozenset((browser_engine,))


def _direct_app_request(text,browser_engine="chrome"):
    """Whole explicit app launch/focus request, fixed reusable app identities."""
    value=_norm(_addressed_text(text)).strip(" .!")
    value=re.sub(r"^(?:(?:please|kindly|ab|now)\b[ ,:]+)+","",value)
    aliases={"chrome":("chrome","google chrome","क्रोम"),"edge":("edge","microsoft edge","एज","माइक्रोसॉफ्ट एज"),
             "browser":("browser","ब्राउज़र"),"brave":("brave","brave browser","ब्रेव"),
             "notepad":("notepad","note pad","नोटपैड","नोट पैड")}
    for app,words in aliases.items():
        target="(?:"+"|".join(map(re.escape,words))+")"
        if (re.fullmatch(r"(?:open|launch|start)\s+(?:the\s+)?"+target,value) or
                re.fullmatch(target+r"\s+(?:kholo|khol do|open karo|खोलो|खोल दो)",value)):
            return ("chrome" if app in (browser_engine,"browser") else ("unapproved_browser" if app in ("chrome","edge","brave") else app)),"open"
        if (re.fullmatch(r"(?:switch to|return to|go back to)\s+(?:the\s+)?"+target,value) or
                re.fullmatch(target+r"\s+(?:(?:par|mein|me)\s+)?(?:wapas jao|waapas jao|switch karo|वापस जाओ)",value)):
            return ("chrome" if app in (browser_engine,"browser") else ("unapproved_browser" if app in ("chrome","edge","brave") else app)),"switch"
    return None,None


def sequence_command_kind(text):
    """Independent exact vocabulary; no model-derived action fields."""
    if not _plain(text,MAX_TRANSCRIPT) or _private_text(text):return None
    if text in ("Open chrome","Open Chrome","Open browser","Open Browser","Open Edge","Open edge","Open Microsoft Edge"):return "open_chrome"
    if text.startswith("Search for ") and _direct_search_query(text)==text[len("Search for "):]:return "search"
    if text in tuple("Open "+rank+" result" for rank in ("first","second","third","fourth","fifth")) and _rank_request(text) is not None:return "open_result"
    if text=="Summarize this screen" and _read_only_request(text):return "summarize"
    if text=="Go back" and _back_request(text):return "back"
    if text.startswith("Save summary directly as ") and _direct_named_summary(text) is not None:return "save_direct"
    if text.startswith("Save summary as ") and _named_summary(text) is not None:return "save_notepad"
    return None


def sequence_kinds(commands):
    """Dynamically checked dependency order; never use older session evidence.

    A browser sequence starts with its own search (optional initial Chrome
    open). Navigation invalidates a summary; final save requires a successful
    summary of the exact current page. One final file at most. No generic
    app/mouse/keyboard script or hardcoded objective-specific workflow.
    """
    if type(commands) is not tuple or not 2<=len(commands)<=5:return None
    kinds=tuple(sequence_command_kind(text) for text in commands)
    if any(k is None for k in kinds):return None
    page="";summary=False
    for index,kind in enumerate(kinds):
        if kind=="open_chrome":
            if index!=0:return None
        elif kind=="search":page="search";summary=False
        elif kind=="open_result":
            if page!="search":return None
            page="result";summary=False
        elif kind=="back":
            if page!="result":return None
            page="search";summary=False
        elif kind=="summarize":
            if page not in ("search","result") or summary:return None
            summary=True
        elif kind in ("save_direct","save_notepad"):
            if not summary or index!=len(kinds)-1:return None
    if "search" not in kinds:return None
    return kinds


def selected_sequence_kinds(commands, aliases, active, *, allow_compare=False):
    """Bounded DAG of independently reviewed selected snapshots; exact aliases."""
    if type(commands) is not tuple or not 3<=len(commands)<=10 or active not in aliases:return None
    collected=set();kinds=[];compared=False
    for i,command in enumerate(commands):
        alias=_selected_switch_request(command) if type(command) is str else None
        if alias is not None and command=="Switch to "+alias:
            if compared or alias not in aliases or alias==active or alias in collected:return None
            # A switch must be followed immediately by its own summary.
            if i+1>=len(commands) or commands[i+1]!="Summarize this screen":return None
            active=alias;kinds.append("selected_switch")
        elif command=="Summarize this screen":
            if compared or active in collected:return None
            collected.add(active);kinds.append("selected_summary")
        elif command=="Compare retained summaries":
            if compared or not allow_compare or len(collected)<2 or active not in collected:return None
            compared=True;kinds.append("selected_compare")
        elif type(command) is str and command.startswith("Save combined retained summaries directly as ") and _combined_named_summary(command) is not None:
            if i!=len(commands)-1 or len(collected)<2 or active not in collected:return None
            kinds.append("selected_save")
        else:return None
    return tuple(kinds) if len(collected)>=2 and kinds[-1] in ("selected_summary","selected_compare","selected_save") else None


def _reply_phrase(text):
    """Exact bounded wake-free read-only phrase; no open vocabulary."""
    if type(text) is not str or not text.isprintable():return None
    n=_norm(text)
    if n.endswith(("?",".","!")):n=n[:-1].strip()
    return n if n in REPLY_PHRASES else None


def _back_request(text):
    """Addressed exact return objective only, not a generic history shortcut."""
    n=_norm(_addressed_text(text)).strip(" .!")
    n=re.sub(r"^(?:(?:please|kindly|ab|now|कृपया|अब)\b[ ,:]+)+","",n)
    return bool(re.fullmatch(r"(?:go back|return to (?:the )?previous page|open (?:the )?previous page|"
        r"previous page|back|wapas jao|waapas jao|pichhe jao|peeche jao|previous page kholo|"
        r"वापस जाओ|पीछे जाओ|पिछला पेज खोलो)",n))


def _addressed_text(text):
    """Remove only bounded direct address/politeness, never mutate provenance."""
    return re.sub(r"^\s*(?:(?:hey\s+)?(?:cloudy|skydive|sky dive|aero|bro)\b[ ,:]+)+", "",text,flags=re.I)


def _word(text, words):
    return any(re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text) for word in words)


def selected_structural_kinds(command):
    """Explicit operation vocabulary; local broker chooses actual controls."""
    if (type(command) is not ControlCommand or command.read_only or command.ordinal_only or
            command.reference_only or command.back_only or command.follow_up or command.selected_switch_alias is not None or command.search_query is not None):
        return ()
    from .local_interaction import parse_routine
    literal=parse_routine(command.transcript)
    if literal is not None and literal.kind in {"scroll","expand","collapse","focus","select"}:
        return (literal.kind,)
    heard=_norm(command.transcript)
    words={"scroll":("scroll","स्क्रॉल"),"expand":("expand","विस्तार"),
           "collapse":("collapse","सिकोड़ो"),"focus":("focus","फोकस"),
           "wait":("wait","इंतजार")}
    allowed=[kind for kind,aliases in words.items() if _word(heard,aliases)]
    if _word(heard,("tab","टैब")) and _word(heard,("select","choose","switch","open","kholo","chuno","खोलो","चुनो")):
        allowed.append("select")
    return tuple(allowed)


def _contains_literal(text, literal):
    if not literal:
        return False
    return re.search(r"(?<!\w)" + re.escape(_norm(literal)) + r"(?!\w)", _norm(text)) is not None


def _private_text(value):
    # Conservative automatic-lane check; not a comprehensive DLP scanner.
    return (bool(re.search(r"(?i)(?:password|api[-_ ]?key|otp|token|recovery phrase|seed phrase|passphrase|private key|secret key|backup codes?|routing number|account number|(?:upi\s+)?pin)\s*[:=]",value))
            or bool(re.search(r"[A-Za-z]:[\\/]|\\\\|-----BEGIN|[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|(?:\d[ -]?){10,}",value,re.I))
            or bool(re.search(r"\b(?:my|our|meri|mera|mere)\s+(?:[\w-]+\s+){0,3}(?:recovery phrase|seed phrase|passphrase|private key|private ssh key|secret key|api key|password|otp|bank|routing number|account number|card number|backup code|social security number|aadhaar|aadhar|home address|street address)\b",_norm(value)))
            or _word(_norm(value),("private ssh key",))
            or bool(re.search(r"(?i)\b(?:upi\s+)?pin\s*(?:number\s*)?\d{3,8}\b",value))
            or bool(re.search(r"(?i)\b(?:routing number|account number|social security number)\s*(?:[:=]\s*)?\d[\d -]{5,}",value)))


def _public_query(value):
    return (_plain(value,MAX_QUERY) and not _private_text(value)
            and not _word(_norm(value),("my documents","my files","my file","my desktop","local file","local folder","my password","mera file","meri file","mere documents")))


def _indirect(text):
    """Reject interrogative, quoted/historical or uncertain reported intent."""
    normalized=_norm(text)
    # Hindi demonstrative "is page ki ... karo" is not English "is ...?".
    hindi_demonstrative=bool(re.match(r"^is\s+\w+\s+(?:ki|ka|ke|ko|par|mein)\b",normalized) and _word(normalized,("karo","kar do","likho","kholo","samjhao")))
    return ((bool(re.match(r"^(?:please\s+)?(?:how|why|what|where|when|who|which|would|could|should|do|did|does|is|are|was|were|have you|has|had|can i|can you explain|kya|kaise|kyu|क्या|कैसे)\b",normalized)) and not hindi_demonstrative)
            or _word(normalized,("i said","i told","i asked","i wonder","i wondered","i thought","i was thinking","i was wondering","i might","i may","whether","yesterday","last time","earlier i","maine kaha","maine bola","मैंने कहा","मैंने बोला","soch raha","सोच रहा")))


def _imperative(text):
    """Only affirmative directly addressed command structures auto-execute.

    Not a natural-language planner; arbitrary command objects remain dynamic.
    Questions, reported speech, speculation and indirect desire without a
    deliberate correction marker stay in the review/conversation lane.
    """
    n=_norm(text).strip(".! ")
    if "?" in n:
        return False
    correction=bool(re.match(r"^(?:ruko|रुको|actually|instead|ab|now)\b[ ,:]*",n))
    n=re.sub(r"^(?:(?:please|kindly|bro|cloudy|ab|now|actually|instead|ruko|रुको|कृपया|अब)\b[ ,:]+)+","",n)
    n=re.sub(r"^(?:i want you to|can you please)\s+","",n)
    if re.match(r"^(?:i|we|you|he|she|they|someone|suppose|maybe|perhaps|if|when|agar|maan lo|मान लो|मैंने|maine)\b",n):
        return False
    if re.match(r"^(?:open|launch|start|search|find|google|click|select|choose|scroll|expand|collapse|focus|wait|switch|show|summarize|explain|write|type|draft|save|change)\b",n):
        return True
    if re.search(r"(?:\b(?:kholo|khol|khol do|karo|kar do|kariye|likho|likh do|samjhao|dhundo|dhundho|dekhao|dikhao|chuno|खोलो|खोल दो|करो|कर दो|लिखो|लिख दो|समझाओ|ढूंढो|खोजो|दिखाओ|चुनो|सेव करो))$",n):
        return True
    return correction and bool(re.match(r"^(?:mujhe|मुझे)\s+.+\s+(?:chahiye|चाहिए)$",n))


def _read_only_request(text):
    """Unambiguous whole-utterance request to describe the current screen.

    This admission never grants launch, navigation, save, or mutation, even
    if the model proposes them. Exact local source checks remain mandatory.
    """
    n=_norm(text).strip(" .?!")
    n=re.sub(r"^(?:(?:please|kindly|bro|cloudy|ab|now|कृपया|अब)\b[ ,:]+)+","",n)
    return bool(re.fullmatch(r"(?:what is visible|what (?:is|do you see) on (?:my|the|this) screen|what do you see|"
        r"(?:explain|describe|summarize|show me) (?:this|the|my|current) (?:screen|page|desktop)|"
        r"(?:explain|describe|summarize) what (?:you see|is visible)|"
        r"(?:meri |is |ye |my )?screen (?:dekho|dekh lo|samjhao)|"
        r"(?:meri |is |ye )?screen par kya (?:hai|dikh raha hai)|"
        r"(?:is|ye) page (?:ki important information |ka summary )?(?:summarize|summary|explain) karo|"
        r"(?:iski|iska|is page ka) summary (?:batao|samjhao)|"
        r"(?:मेरी )?स्क्रीन (?:देखो|समझाओ)|स्क्रीन पर क्या दिख रहा है)",n))


def _teaching_request(text):
    """Exact visible-context instructional request, no action permission."""
    n=_norm(_addressed_text(text)).strip(" .?!")
    n=re.sub(r"^(?:(?:please|kindly|ab|now|कृपया|अब)\b[ ,:]+)+","",n)
    return bool(re.fullmatch(r"(?:(?:teach me|show me|explain) how to use (?:this|the current) (?:app|application|screen|feature|control)|"
        r"explain (?:this|the current) (?:feature|control)|"
        r"(?:mujhe |mujhko )?(?:ye|yeh|is) (?:feature|app|control|screen) (?:sikhao|sikhado|sikha do|samjhao)|"
        r"(?:मुझे )?(?:ये|यह|इस) (?:फीचर|ऐप|स्क्रीन|कंट्रोल) (?:सिखाओ|सिखा दो|समझाओ))",n))


def _mixed_read_only(text):
    # A description request must not smuggle an additional action through the
    # ordinary imperative branch. Mixed objectives can use separate turns.
    for match in re.finditer(r"\s+(?:and(?:\s+then)?|then|aur|और|phir|फिर)\s+|[;,.!?]",text,re.I):
        if text[match.end():].strip() and (_read_only_request(text[:match.start()]) or _teaching_request(text[:match.start()])):
            return True
    return False


def _reference_request(text):
    """Explicit deictic visible-link reference, without target authority."""
    n=_norm(_addressed_text(text)).strip(" .!")
    n=re.sub(r"^(?:(?:please|kindly|ab|now|कृपया|अब)\b[ ,:]+)+","",n)
    return bool(re.fullmatch(r"(?:open|click) (?:this|that)(?: (?:one|result|link))?|"
        r"(?:is|ye|yeh|us|wo|woh)(?: (?:wala|waala|result|link|one))? (?:kholo|khol do|open karo|click karo)|"
        r"(?:isko|usko|ise|use) (?:kholo|khol do|open karo)|"
        r"(?:इस|उस|ये|वो|यह|वह)(?: (?:वाला|लिंक|रिजल्ट|नतीजा))? (?:खोलो|खोल दो)|"
        r"(?:इसे|उसे|इसको|उसको) (?:खोलो|खोल दो)",n))


def _mixed_reference(text):
    for match in re.finditer(r"\s+(?:and(?:\s+then)?|then|aur|और|phir|फिर)\s+|[;,.!?]",text,re.I):
        if text[match.end():].strip() and _reference_request(text[:match.start()]):
            return True
    return False


def _correction_query(text):
    """Literal follow-up only; caller must already have a verified search."""
    m=re.fullmatch(r"\s*(?:ruko|actually|instead|रुको)\s*[, :]\s*(?:(?:mujhe|मुझे|sirf|सिर्फ)\s+)?(.+?)\s+(?:chahiye|चाहिए|dikhao|दिखाओ)\s*[.!]?\s*",text,re.I|re.S)
    if m is None:return None
    value=m.group(1).strip()
    return value if _public_query(value) and not _word(_norm(value),("open","launch","kholo","save","write","delete","send","email","login","password")) else None


def _search_candidate(text):
    m=re.fullmatch(r"\s*(?:please\s+)?(?:search(?:\s+for)?|find|google)\s+(.+?)\s*[.!?]?\s*",text,re.I|re.S)
    if m is not None:
        return m.group(1).strip(),False
    m=re.fullmatch(r"\s*(.+?)\s+(?:search(?:\s+(?:karo|kar do|kariye))?|सर्च\s+करो|खोजो)\s*[.!]?\s*",text,re.I|re.S)
    if m is None:
        return None
    return m.group(1).strip(),True


def _direct_search_query(text):
    """Bind a plainly addressed search-only turn, not general command parsing.

    This allows harmless *research about* a risky operation, without treating
    the literal search terms as executable instructions for later actions.
    More complicated/mixed objectives use the ordinary independent gate.
    """
    candidate=_search_candidate(text)
    if candidate is None or _indirect(text):return None
    query,suffix=candidate
    if suffix:
        if (re.match(r"^(?:do not|don't|dont|never|not|mat|मत|nahi|नहीं|ruko|रुको|stop|say|pretend)\b",_norm(query)) or
                _word(_norm(query),("open","launch","kholo","खोलो","write","likho","लिखो","save"))):
            return None
    if (not _public_query(query) or re.search(r"\b(?:and|then|aur)\s+(?:send|delete|purchase|buy|login|publish|save)\b",query,re.I)):
        return None
    return query


def _positive(text):
    """Conservative automatic capability filter; uncertain commands can be reviewed.

    This is not a task planner or speech-recognition claim. The local command
    mode must be explicit, and the model still proposes dynamic structured
    steps. Deny obvious questions, negation, consequential requests and mixed
    instruction injection instead of guessing that an utterance is harmless.
    """
    normalized = _norm(text)
    if _indirect(text):
        return False
    if ("?" in normalized or any(ch in normalized for ch in ('"','“','”','‘','’','`'))
            or _word(normalized, ("don't", "dont", "do not", "not", "never", "mat", "मत", "नहीं", "nahi", "no need", "pretend", "imagine", "hypothetical", "example", "say", "repeat", "teach me", "sikhao", "सिखाओ", "how to", "how do", "how does", "kaise", "कैसे", "what if", "do you know", "tell me how", "should i", "can i"))
            or re.search(r"(?<!\w)'[^']+'(?!\w)",normalized)):

        return False
    if re.match(r"^(?:how\b|why\b|what\b|where\b|when\b|would\b|could\b|kya\b|kaise\b|kyu\b|क्या\b|कैसे\b)", normalized):
        return False
    if _word(normalized, ("payment", "pay", "purchase", "buy", "send", "email", "publish", "post", "delete", "remove", "overwrite", "password", "otp", "credential", "login", "log in", "sign in", "पैसे", "भुगतान", "खरीद", "भेजो", "हटाओ", "पासवर्ड", "भेज", "khareed", "bhejo", "hatado")):
        return False
    # Deliberate hold-to-command is not a guarantee that a conversational
    # hello, arbitrary quotation, or ambient phrase was a desktop objective.
    return _word(normalized,("open","launch","start","kholo","khol","खोलो","खोल","search","find","google","सर्च","खोज","ढूंढ","dhundo","dhundho",
        "click","select","choose","chuno","चुनो","scroll","expand","collapse","focus","wait","switch","show","summarize","summary","explain","samjhao","सारांश","समझाओ",
        "write","type","draft","likh","likho","लिख","लिखो","टाइप","save","सेव","सहेज","सहेजो","chahiye","चाहिए","instead","actually","change"))


def _host(value):
    if type(value) is not str or len(value)>253 or not value.isascii() or value!=value.lower():
        return False
    if value.endswith((".local", ".localhost", ".internal", ".intranet", ".lan", ".home", ".test", ".invalid", ".example", ".onion")) or "." not in value:
        return False
    try:
        ip_address(value)
        return False
    except ValueError:
        pass
    # Exact literal host; reject unusual forms, numeric TLD and host wildcards.
    labels=value.split(".")
    return (labels[-1].isalpha() and len(labels[-1])>=2 and
            not any(x.startswith("xn--") or x in {"login","signin","account","accounts","payment","checkout","billing","admin","password","session","token","download","delete","purchase","buy"} for x in labels) and
            all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in labels))


def _public_url(url, hosts, *, result=False):
    if not _plain(url, 4096) or any(c.isspace() or c=="\\" for c in url):
        return False
    try:
        p=urlsplit(url)
        if (p.scheme!="https" or p.username is not None or p.password is not None or p.port not in (None,443)
                or not _host(p.hostname) or p.hostname not in hosts or p.fragment):
            return False
        if re.search(r"(?:^|/)(?:login|signin|sign-in|oauth|checkout|purchase|pay|settings|account|logout|delete|download)(?:/|$)",p.path,re.I):
            return False
        if result and p.query:
            # Ordinary public result navigation only. No arbitrary query data
            # or redirect targets. Common public video identifiers are allowed.
            return (p.hostname in {"youtube.com","www.youtube.com"} and p.path=="/watch" and
                    re.fullmatch(r"v=[A-Za-z0-9_-]{11}",p.query) is not None)
        return True
    except (ValueError, UnicodeError):
        return False


def _search_url(url, query, hosts):
    if not _public_url(url,hosts):
        return False
    try:
        p=urlsplit(url)
        # The native browser adapter independently proves this exact search.
        return (p.hostname=="www.google.com" and p.path=="/search" and
                parse_qs(p.query,keep_blank_values=True).get("q")==[query])
    except (ValueError, UnicodeError):
        return False


def _verified_search_source(url,hosts):
    try:
        values=parse_qs(urlsplit(url).query,keep_blank_values=True).get("q")
        return type(values) is list and len(values)==1 and _public_query(values[0]) and _search_url(url,values[0],hosts)
    except (TypeError,ValueError,UnicodeError):return False


def _organic_groups(evidence):
    """Validate native-local complete prefix shape without changing its rank."""
    if (type(evidence.groups) is not tuple or not 1<=len(evidence.groups)<=20):return False
    group_ids=set();link_ids=set();urls=set();titles=set()
    for index,group in enumerate(evidence.groups,1):
        if (type(group) is not OrganicResult or type(group.ordinal) is not int or group.ordinal!=index or
                not _plain(group.group_id,128) or not _plain(group.link_id,128) or not _plain(group.title,200) or
                group.group_id in group_ids or group.link_id in link_ids or type(group.url) is not str or group.url in urls):return False
        title=unicodedata.normalize("NFKC",group.title).casefold()
        # Obvious structural/ad labels and duplicate normalized titles cannot
        # confer rank authority. A non-marked title is NOT proof of organic
        # status; that remains the independent native semantic card check.
        markers=r"(?:ads?|advertisements?|sponsored(?: results?)?|promoted(?: results?)?|shopping|people also ask|videos?|images?|web results|search results|about this result|next|previous|more results)"
        if (title in titles or group.title!=group.title.strip() or not _public_query(group.title) or
                re.fullmatch(markers,title) or re.match(markers+r"\s*[:|·–—-]\s*",title)):
            return False
        try:host=urlsplit(group.url).hostname
        except (ValueError,UnicodeError):return False
        # Unapproved preceding groups still count. Only their safe public shape
        # is checked here; selected group gets the separate actual host grant.
        if not _host(host) or not _public_url(group.url,(host,),result=True):return False
        group_ids.add(group.group_id);link_ids.add(group.link_id);urls.add(group.url);titles.add(title)
    return True


def _root(value):
    if value is None:
        return None
    if not _plain(value,260) or "\x00" in value:
        raise Rejected("Select a canonical existing local output directory.")
    win=PureWindowsPath(value)
    if re.fullmatch(r"[A-Za-z]:", win.drive) and win.is_absolute():
        if len(win.parts)<2 or any(p in {".",".."} or p.endswith((" ",".")) for p in win.parts[1:]) or ":" in value[2:]:
            raise Rejected("Output directory must be an explicit local non-root path.")
        # The independent native workspace gate must pin/check the real root.
        return ("windows",ntpath.normcase(ntpath.normpath(value)))
    posix=PurePosixPath(value)
    if not posix.is_absolute() or len(posix.parts)<2 or ".." in posix.parts:
        raise Rejected("Output directory must be an explicit local non-root path.")
    return ("posix",str(posix))


def _safe_output(path, root):
    if root is None or not _plain(path,260):
        return False
    platform,pinned=root
    try:
        if platform=="windows":
            p=PureWindowsPath(path)
            raw=path.replace("/","\\").split("\\")[1:]
            if (not p.is_absolute() or not re.fullmatch(r"[A-Za-z]:",p.drive) or ":" in path[2:]
                    or any(not part or part in {".",".."} or part.endswith(("."," ")) for part in raw)):
                return False
            # Exact direct child avoids alias traversal or changing directories.
            if ntpath.normcase(ntpath.normpath(str(p.parent)))!=pinned or any(x==".." for x in p.parts):
                return False
        else:
            p=PurePosixPath(path)
            if (not p.is_absolute() or str(p.parent)!=pinned or ".." in p.parts or
                    any(not x or x in {".",".."} for x in path.split("/")[1:])):
                return False
        validate_parts((p.name,),"text")
        return True
    except (Rejected,ValueError):
        return False


def _same_output(a,b,root):
    return (_safe_output(a,root) and _safe_output(b,root) and
            (ntpath.normcase(ntpath.normpath(a))==ntpath.normcase(ntpath.normpath(b))
             if root[0]=="windows" else a==b))


def _digest(text):
    return sha256(text.replace("\r\n","\n").replace("\r","\n").encode("utf-8",errors="strict")).hexdigest()


def _text_digest(text):
    if not _plain(text,MAX_TEXT,multiline=True):
        return None
    try:
        return _digest(text)
    except UnicodeError:
        return None


@dataclass(frozen=True)
class UnifiedSwitchPermit:
    epoch: int
    sequence: int
    source_lane: str
    destination_lane: str
    voice_revision: int
    command_revision: int
    token: str = field(repr=False)
    cancel: threading.Event = field(repr=False,compare=False)


@dataclass(frozen=True)
class UnifiedRoutedCommand:
    """Exact local sealed user turn plus a one-use verified lane continuation."""
    switch: UnifiedSwitchPermit
    transcript: str = field(repr=False)
    voice_revision: int
    command_revision: int
    destination_lane: str
    selected_alias: str | None = None
    sequence_commands: tuple[str,...] | None = None
    @property
    def cancel(self):return self.switch.cancel


class UnifiedSessionAuthority:
    """Single local lease for two independently reviewed capability lanes.

    Shared lock, budgets and command revisions; no capability union or model
    lane switching. The local native controller verifies actual focus/state.
    """
    def __init__(self, *, authorized, ttl_seconds=600, max_commands=8, max_actions=24,
                 allow_live_frames=False, clock=time.monotonic):
        if (authorized is not True or type(ttl_seconds) is not int or not 1<=ttl_seconds<=MAX_TTL or
                type(max_commands) is not int or not 1<=max_commands<=MAX_COMMANDS or
                type(max_actions) is not int or not 1<=max_actions<=MAX_ACTIONS or not callable(clock) or
                type(allow_live_frames) is not bool or (allow_live_frames and ttl_seconds>120)):
            raise Rejected("Explicit finite unified session authorization required.")
        self._lock=threading.RLock();self._clock=clock
        self._issued=clock();self._expires=self._issued+ttl_seconds
        self._max_commands=max_commands;self._max_actions=max_actions
        self._epoch=0;self._commands=0;self._actions=0;self._last_voice=-1;self._last_turn=-1
        self._lanes={};self._active=None;self._closed=False;self._pending=None;self._voice_current=None
        self._route=None;self._admitting_route=None
        self._live_frames_opt_in=allow_live_frames

    def _register(self, lane, scope):
        with self._lock:
            if (self._closed or self._active is not None or lane not in ("browser","selected") or lane in self._lanes or
                    scope.allow_reply_slot or not scope.allow_provider_frames or
                    (self._live_frames_opt_in and not scope.hands_free_consent) or
                    (scope.allow_live_frames and (not self._live_frames_opt_in or not scope.hands_free_consent or
                        (lane=="selected" and (scope.paired_selected or scope.selected_structural_direct_save)))) or
                    (lane=="selected" and not scope.selected_structural) or
                    (lane=="browser" and (scope.selected_structural or "chrome" not in scope.approved_apps)) or
                    (scope.output_directory is not None and any(s.output_directory is not None for s in self._lanes.values()))):
                raise Rejected("Unified scope requires two separate reviewed lanes and at most one output grant.")
            self._lanes[lane]=scope

    def arm(self, *, initial_lane="selected"):
        with self._lock:
            if (self._closed or self._active is not None or set(self._lanes)!={"browser","selected"} or
                    initial_lane not in self._lanes or not self._issued<=self._clock()<=self._expires or
                    (self._live_frames_opt_in and not self.live_scopes)):
                raise Rejected("Both independent reviewed lanes must be registered before one local arm.")
            self._active=initial_lane

    def _live(self):
        return (not self._closed and self._active in self._lanes and self._issued<=self._clock()<=self._expires and
                all(not child._closed and child._selected_pair_valid for child in self._lanes.values()))

    def _lane_live(self, scope):
        return self._live() and self._pending is None and self._lanes[self._active] is scope

    @property
    def deadline(self):return self._expires
    @property
    def max_commands(self):return self._max_commands
    @property
    def max_actions(self):return self._max_actions
    @property
    def remaining_seconds(self):
        with self._lock:return max(0.,self._expires-self._clock()) if self._live() else 0.
    @property
    def remaining_commands(self):
        with self._lock:return max(0,self._max_commands-self._commands)
    @property
    def remaining_actions(self):
        with self._lock:return max(0,self._max_actions-self._actions)
    @property
    def active_lane(self):
        with self._lock:return self._active if self._live() and self._pending is None else None
    @property
    def active_scope(self):
        with self._lock:return self._lanes.get(self.active_lane)
    @property
    def selected_structural(self):return self.active_lane=="selected"
    @property
    def allow_provider_frames(self):
        scope=self.active_scope
        return bool(scope is not None and scope.allow_provider_frames)
    @property
    def allow_live_frames(self):return bool(self.live_scopes)
    @property
    def live_scopes(self):
        """Immutable exact opted child identities, never a capability union."""
        with self._lock:
            return tuple((lane,self._lanes[lane]) for lane in ("browser","selected")
                         if self._live_frames_opt_in and lane in self._lanes and self._lanes[lane].allow_live_frames)
    @property
    def active_live_scope(self):
        with self._lock:
            child=self.active_scope
            return child if child is not None and any(scope is child for _,scope in self.live_scopes) else None
    def idle_frame_epoch(self):
        with self._lock:
            child=self.active_live_scope
            return child.idle_frame_epoch() if child is not None else None
    @property
    def allow_reply_slot(self):return False
    @property
    def hands_free_consent(self):
        with self._lock:return bool(self._lanes and all(s.hands_free_consent for s in self._lanes.values()))

    @staticmethod
    def _switch_request(transcript):
        if not _plain(transcript,MAX_TRANSCRIPT,multiline=True):return None
        match=re.fullmatch(r"(?:switch to|return to) (browser|selected) lane",_norm(_addressed_text(transcript)).strip(" .!"))
        return match.group(1) if match else None

    @staticmethod
    def _named_request(transcript):
        if not _plain(transcript,MAX_TRANSCRIPT,multiline=True):return None
        match=re.fullmatch(r"(?:(?:switch|return) to|show) (paint|calculator|notepad)",
                           _norm(_addressed_text(transcript)).strip(" .!"))
        return match.group(1) if match else None

    def _named_alias_for(self,transcript):
        name=self._named_request(transcript)
        selected=self._lanes.get("selected");browser=self._lanes.get("browser")
        if name is None or selected is None or browser is None or (name=="notepad" and "notepad" in browser.approved_apps):return None
        grants=tuple((grant.alias,grant.identity) for grant in selected.selected_targets) if selected.paired_selected else (
            ("current window",selected.selected_route_identity),)
        matches=tuple(alias for alias,identity in grants if _reviewed_app_name(identity)==name)
        return matches[0] if len(matches)==1 else None

    def _admit_switch_turn(self, transcript, voice_revision, command_revision, voice_current):
        if (not self._live() or self._pending is not None or self._commands>=self.max_commands or self._actions>=self.max_actions or
                not _plain(transcript,MAX_TRANSCRIPT,multiline=True) or type(voice_revision) is not int or voice_revision<=self._last_voice or
                type(command_revision) is not int or command_revision<=self._last_turn or not callable(voice_current)):
            raise Rejected("No new current sealed unified command is authorized.")
        source=self._lanes[self._active]
        # A prior possible dispatch must be settled by the native controller;
        # never let another lane run while its result is uncertain.
        if source._pending is not None or source._selected_step_pending is not None or source._selected_switch_pending is not None:
            self.close()
            raise Rejected("Prior native action unsettled; re-arm both reviewed lanes.")
        source._revoke_locked()
        self._last_voice=voice_revision;self._last_turn=command_revision;self._commands+=1
        try:current=voice_current() is True
        except Exception:current=False
        if not current:raise Rejected("Sealed local unified command is stale.")

    def reserve_switch(self,transcript,voice_revision,command_revision,*,voice_current):
        with self._lock:
            self._admit_switch_turn(transcript,voice_revision,command_revision,voice_current)
            dest=self._switch_request(transcript)
            if dest not in self._lanes or dest==self._active or not all(not s._closed and s._selected_pair_valid for s in self._lanes.values()):
                raise Rejected("Use one exact directed reviewed lane switch; no implicit focus or launch.")
            self._actions+=1
            permit=UnifiedSwitchPermit(self._epoch,self._actions,self._active,dest,voice_revision,command_revision,secrets.token_hex(24),threading.Event())
            self._pending=permit;self._voice_current=voice_current
            return permit

    def switch_current(self,permit):
        with self._lock:
            valid=(self._live() and type(permit) is UnifiedSwitchPermit and self._pending is permit and
                   permit.epoch==self._epoch and permit.source_lane==self._active and not permit.cancel.is_set())
            if valid:
                try:valid=self._voice_current() is True
                except Exception:valid=False
            if not valid and self._pending is permit:self.close()
            return valid

    def finish_switch(self,permit,*,source_verified=False,target_verified=False):
        with self._lock:
            if self._route is not None:
                if self._pending is permit:self.close()
                raise Rejected("Routed lane transition requires its exact sealed continuation.")
            if (not self.switch_current(permit) or source_verified is not True or target_verified is not True):
                if self._pending is permit:self.close()
                raise Rejected("Unified lane transition did not independently verify; re-arm both lanes.")
            self._active=permit.destination_lane;self._pending=None;self._voice_current=None
            self._epoch+=1;permit.cancel.set()
            return ControlReceipt("switch_lane",self._active,permit.sequence,True)

    def _reserve_route(self,transcript,voice_revision,command_revision,*,voice_current,query):
        self._admit_switch_turn(transcript,voice_revision,command_revision,voice_current)
        browser=self._lanes["browser"]
        interpreted=_addressed_text(transcript)
        app,mode=_direct_app_request(interpreted,browser.browser_engine)
        if (self._active!="selected" or "chrome" not in browser.approved_apps or
                not _browser_engine_compatible(interpreted,browser.browser_engine) or
                _private_text(transcript) or "?" in transcript or _indirect(interpreted) or
                (query is not None and not _imperative(interpreted)) or
                ((app!="chrome" or mode not in ("open","switch") or
                  (mode=="switch" and not browser._identities.get("chrome"))) if query is None else _direct_search_query(interpreted)!=query)):
            raise Rejected("No exact independently authorized ordinary route.")
        required=2+(1 if query is not None and not browser._identities.get("chrome") else 0)
        if self.remaining_actions<required:
            raise Rejected("Insufficient global action budget for the complete routed request.")
        self._actions+=1
        permit=UnifiedSwitchPermit(self._epoch,self._actions,self._active,"browser",voice_revision,command_revision,secrets.token_hex(24),threading.Event())
        route=UnifiedRoutedCommand(permit,transcript,voice_revision,command_revision,"browser")
        self._pending=permit;self._voice_current=voice_current;self._route=route
        return route

    def _reserve_named_route(self,transcript,voice_revision,command_revision,*,voice_current,alias):
        self._admit_switch_turn(transcript,voice_revision,command_revision,voice_current)
        selected=self._lanes["selected"]
        active=selected.active_selected_alias if selected.paired_selected else "current window"
        if self._active!="browser" or alias is None or self._named_alias_for(transcript)!=alias:
            raise Rejected("The requested reviewed app name is unavailable or ambiguous; use an exact lane/window alias.")
        if self.remaining_actions<(1 if alias==active else 2):
            raise Rejected("Insufficient global action budget for the exact reviewed app return.")
        self._actions+=1
        permit=UnifiedSwitchPermit(self._epoch,self._actions,self._active,"selected",voice_revision,command_revision,secrets.token_hex(24),threading.Event())
        route=UnifiedRoutedCommand(permit,transcript,voice_revision,command_revision,"selected",alias)
        self._pending=permit;self._voice_current=voice_current;self._route=route
        return route

    def _reserve_compound_route(self,transcript,voice_revision,command_revision,*,voice_current,compound):
        self._admit_switch_turn(transcript,voice_revision,command_revision,voice_current)
        browser=self._lanes["browser"]
        if self._active!="selected" or not _browser_engine_compatible(transcript,browser.browser_engine) or _compound_request(transcript)!=compound or not browser.allow_compound_research or browser._save_used or (compound[3] and not browser.allow_compound_comparison) or (_subject_criteria(transcript) and not browser.allow_subject_comparison):
            raise Rejected("No exact separately consented compound public research route.")
        required=3*compound[1]+(2 if browser._identities.get("chrome") else 3)+int(compound[3])
        if self.remaining_actions<required:raise Rejected("Not enough global actions for routed compound research and verified output.")
        self._actions+=1
        permit=UnifiedSwitchPermit(self._epoch,self._actions,self._active,"browser",voice_revision,command_revision,secrets.token_hex(24),threading.Event())
        route=UnifiedRoutedCommand(permit,transcript,voice_revision,command_revision,"browser")
        self._pending=permit;self._voice_current=voice_current;self._route=route
        return route

    def routed_switch_current(self,route):
        with self._lock:
            return type(route) is UnifiedRoutedCommand and self._route is route and self.switch_current(route.switch)

    def finish_routed_switch(self,route,*,source_verified=False,target_verified=False):
        """Atomically admit the original sealed command, never a second turn."""
        with self._lock:
            if not self.routed_switch_current(route) or source_verified is not True or target_verified is not True:
                if self._route is route:self.close()
                raise Rejected("Routed native transition did not verify.")
            voice_current=self._voice_current
            self._route=None;self._pending=None;self._voice_current=None
            self._active=route.destination_lane;self._epoch+=1
            child=self._lanes[route.destination_lane]
            if route.destination_lane=="selected":
                active=child.active_selected_alias if child.paired_selected else "current window"
                if self._named_alias_for(route.transcript)!=route.selected_alias:
                    self.close();raise Rejected("Reviewed app route no longer uniquely matches.")
                if route.selected_alias==active:
                    # Exact native destination already verified by the runner;
                    # no additional child operation or second turn.
                    return None
            # Keep the envelope's cancel event alive until execution ends;
            # the switch permit cannot replay because pending was consumed.
            self._admitting_route=route
            try:
                if route.sequence_commands is not None:
                    if route.destination_lane!="browser":raise Rejected("Reviewed browser sequence has no exact browser route.")
                    return child._begin_reviewed_sequence(route.sequence_commands,route.voice_revision,route.command_revision,
                        voice_current=voice_current,route=route)
                return child._begin_command(route.transcript,route.voice_revision,route.command_revision,
                    voice_current=voice_current,route=route)
            except Exception:
                self.close()
                raise
            finally:self._admitting_route=None

    def fail_routed_switch(self,route):
        with self._lock:
            if self._route is route:self.close()

    def fail_switch(self,permit):
        with self._lock:
            if self._pending is permit:self.close()

    def begin_command(self,transcript,voice_revision,command_revision,*,voice_current,follow_up=False,followup_offer=None,local_intent=None):
        with self._lock:
            if follow_up is not False or followup_offer is not None or local_intent is not None:
                raise Rejected("Unified scope has no wake-free follow-up authority.")
            interpreted=_addressed_text(transcript) if type(transcript) is str else ""
            normalized=_norm(interpreted)
            browser_scope=self._lanes.get("browser")
            if not _browser_engine_compatible(interpreted,browser_scope.browser_engine if browser_scope is not None else None):
                self._admit_switch_turn(transcript,voice_revision,command_revision,voice_current)
                raise Rejected("Explicit browser engine differs from or is ambiguous under the selected engine grant; no fallback or launch.")
            compound=_compound_request(interpreted)
            if compound is not None:
                if self.active_lane=="selected":
                    return self._reserve_compound_route(transcript,voice_revision,command_revision,voice_current=voice_current,compound=compound)
                if self.active_lane=="browser":
                    return self.active_scope.begin_command(transcript,voice_revision,command_revision,voice_current=voice_current)
            elif _compound_like(interpreted):
                self._admit_switch_turn(transcript,voice_revision,command_revision,voice_current)
                raise Rejected("Malformed or private compound research topic; no ordinary-search fallback.")
            # A direct literal public search is data, even when its query
            # mentions a lane. Only explicit lane directives enter the local
            # switch parser; mixed/unknown directives cannot reach a planner.
            direct_query=_direct_search_query(interpreted)
            # Reject an independently recognizable second executable clause,
            # not an educational query mentioning an operation as its subject.
            # This consumes the sealed turn through the local switch admission
            # (which cannot grant a permit because the whole grammar fails).
            mixed_query=(direct_query is not None and bool(re.search(
                r"(?:\b(?:and(?:\s+then)?|then|aur|phir|और|फिर)\s+|[;,]\s*)"
                r"(?:please\s+)?(?:(?:switch|return|change|open(?![ -]+source\b)|launch|start|close|click|select|choose|save|write|type|draft|delete|send|publish|buy|pay|search|find|google|scroll|expand|collapse|focus|wait|show|summarize|explain)\b|"
                r"[^;,]+\b(?:kholo|khol do|kar do|karo|likho|likh do|खोलो|खोल दो|करो|कर दो|लिखो|लिख दो)\s*[.!]?$)",normalized)))
            lane_directive=(direct_query is None and
                (_word(normalized,("browser lane","selected lane")) or
                 (_word(normalized,("switch","return","change")) and _word(normalized,("lane",)))))
            if self._switch_request(transcript) is not None or lane_directive or mixed_query:
                return self.reserve_switch(transcript,voice_revision,command_revision,voice_current=voice_current)
            if self._named_request(transcript) is not None:
                alias=self._named_alias_for(transcript)
                if self.active_lane=="browser":
                    browser=self._lanes["browser"];selected=self._lanes["selected"]
                    selected_names=tuple(_reviewed_app_name(grant.identity) for grant in selected.selected_targets) if selected.paired_selected else (
                        _reviewed_app_name(selected.selected_route_identity),)
                    # Preserve the existing exact native editor focus path
                    # only when the reviewed selected lane is definitely not
                    # another Notepad target. Never interpret Show as launch.
                    if (self._named_request(transcript)=="notepad" and
                            re.fullmatch(r"(?:switch|return) to notepad",normalized.strip(" .!")) and
                            _direct_app_request(interpreted)==("notepad","switch") and
                            "notepad" in browser.approved_apps and browser._identities.get("notepad") and
                            all(name is not None and name!="notepad" for name in selected_names)):
                        return browser.begin_command(transcript,voice_revision,command_revision,voice_current=voice_current)
                    return self._reserve_named_route(transcript,voice_revision,command_revision,voice_current=voice_current,alias=alias)
                child=self.active_scope
                if child is not None and child.paired_selected and alias is not None and alias!=child.active_selected_alias:
                    return child._begin_command(transcript,voice_revision,command_revision,voice_current=voice_current,named_alias=alias)
                self._admit_switch_turn(transcript,voice_revision,command_revision,voice_current)
                raise Rejected("Named reviewed target is unavailable, ambiguous, or already the selected lane's exact active window; no input sent.")
            browser_scope=self._lanes.get("browser")
            direct_app_request=_direct_app_request(interpreted,browser_scope.browser_engine if browser_scope is not None else "chrome")
            if direct_app_request[0]=="unapproved_browser":
                self._admit_switch_turn(transcript,voice_revision,command_revision,voice_current)
                raise Rejected("Requested browser is not the explicitly selected engine; no fallback or launch.")
            if self.active_lane=="selected" and (direct_query is not None or direct_app_request in (("chrome","open"),("chrome","switch"))):
                return self._reserve_route(transcript,voice_revision,command_revision,voice_current=voice_current,query=direct_query)
            child=self.active_scope
            if child is None:raise Rejected("No active reviewed unified lane.")
            return child.begin_command(transcript,voice_revision,command_revision,voice_current=voice_current)

    def begin_reviewed_sequence(self,commands,voice_revision,command_revision,*,voice_current):
        with self._lock:
            child=self.active_scope
            if child is None:raise Rejected("Reviewed sequence requires an active exact lane.")
            browser=self._lanes.get("browser")
            if sequence_kinds(commands) is not None:
                if browser is None:raise Rejected("No separately approved browser sequence capability.")
                if self.active_lane=="browser":
                    return browser._begin_reviewed_sequence(commands,voice_revision,command_revision,voice_current=voice_current)
                # A new sealed turn first cancels older work; complete
                # destination/engine/frame/budget preflight happens BEFORE
                # reserving any lane movement or launching a window.
                self._admit_switch_turn(commands[0],voice_revision,command_revision,voice_current)
                browser._reviewed_sequence_preflight(commands,extra_actions=1)
                self._actions+=1
                permit=UnifiedSwitchPermit(self._epoch,self._actions,self._active,"browser",voice_revision,command_revision,secrets.token_hex(24),threading.Event())
                route=UnifiedRoutedCommand(permit,commands[0],voice_revision,command_revision,"browser",sequence_commands=commands)
                self._pending=permit;self._voice_current=voice_current;self._route=route
                return route
            if self.active_lane!="selected":raise Rejected("Reviewed multi-window sequence requires active selected lane.")
            return child.begin_reviewed_sequence(commands,voice_revision,command_revision,voice_current=voice_current)

    def begin_followup(self,*args,**kwargs):raise Rejected("Unified scope has no wake-free follow-up authority.")
    def reply_offer_current(self,offer):return False
    def cancel_reply_offer(self,offer=None):return None
    def current(self,command):
        with self._lock:
            if type(command) is UnifiedSwitchPermit:return self.switch_current(command)
            if type(command) is UnifiedRoutedCommand:return self.routed_switch_current(command)
            child=self.active_scope
            if type(command) is ReviewedSequencePermit:return child is not None and child.sequence_current(command)
            return child is not None and child.current(command)

    def revoke_command(self):
        with self._lock:
            if self._pending is not None:self.close();return
            child=self.active_scope
            if child is not None:child._revoke_locked()

    def invalidate_selected_summary(self):
        with self._lock:
            selected=self._lanes.get("selected")
            if selected is not None:selected.invalidate_selected_summary()

    def close(self):
        with self._lock:
            if self._closed:return
            self._closed=True
            if self._pending is not None:self._pending.cancel.set()
            self._pending=None;self._voice_current=None
            self._route=None;self._admitting_route=None
            self._epoch+=1
            for child in self._lanes.values():child._close_locked()
            self._active=None


class _SharedCounter:
    """Keep old standalone counters; unified children share one owner."""
    def __set_name__(self,owner,name):self.name=name
    def __get__(self,instance,owner=None):
        if instance is None:return self
        authority=instance.__dict__.get("_authority")
        return getattr(authority,self.name) if authority is not None else instance.__dict__[self.name]
    def __set__(self,instance,value):
        authority=instance.__dict__.get("_authority")
        if authority is not None:setattr(authority,self.name,value)
        else:instance.__dict__[self.name]=value


class ControlSession:
    """One user-reviewed app/provider/output scope, finite commands and actions.

    Session consent is a visible local event, not a provider response. The
    caller must use the actual local sealed PTT gate to construct voice_current
    (a zero-argument quick predicate binding transcript + capture revision).
    Native work still requires its existing independent guard and readback.
    Rejected authorization is not a suggestion to bypass or retry.
    """
    _epoch=_SharedCounter();_commands=_SharedCounter();_actions=_SharedCounter()
    _last_voice=_SharedCounter();_last_turn=_SharedCounter()

    def __init__(self, *, authorized, approved_apps=("chrome","notepad"),
                 approved_hosts=("www.google.com",), output_path=None, output_folder=None,
                 allow_provider_frames=False, ttl_seconds=600, max_commands=8,
                 max_actions=24, selected_structural=False, allow_live_frames=False,
                 hands_free_consent=False, allow_reply_slot=False, direct_file_save=False,
                 workspace_identity=None, selected_targets=(), active_selected_alias=None,
                 selected_structural_direct_save=False, selected_summary_source=None,
                 selected_summary_aliases=(),
                 allow_retained_comparison=False,
                 allow_compound_research=False,
                 allow_compound_comparison=False,
                 allow_subject_comparison=False,
                 browser_engine="chrome",
                 selected_route_identity=None,
                 authority=None, lane=None,
                 clock=time.monotonic):
        if (authorized is not True or type(allow_provider_frames) is not bool or
                type(selected_structural) is not bool or
                type(allow_live_frames) is not bool or type(hands_free_consent) is not bool or type(allow_reply_slot) is not bool or type(direct_file_save) is not bool or
                type(approved_apps) is not tuple or (not approved_apps and not selected_structural) or
                type(browser_engine) is not str or browser_engine not in ("chrome","edge") or
                (browser_engine!="chrome" and "chrome" not in approved_apps) or
                type(selected_targets) is not tuple or
                (bool(selected_targets) and (not selected_structural or allow_live_frames or
                                             not _validate_selected_pair(selected_targets,active_selected_alias))) or
                (not selected_targets and active_selected_alias is not None) or
                (direct_file_save and (approved_apps!=("chrome",) or not allow_provider_frames or
                                       output_path is not None or output_folder is None or selected_structural or
                                       not _plain(workspace_identity,256))) or
                type(selected_structural_direct_save) is not bool or
                type(selected_summary_aliases) is not tuple or
                type(allow_retained_comparison) is not bool or
                type(allow_compound_research) is not bool or
                type(allow_compound_comparison) is not bool or (allow_compound_comparison and not allow_compound_research) or
                type(allow_subject_comparison) is not bool or (allow_subject_comparison and not allow_compound_comparison) or
                (allow_compound_research and (not direct_file_save or approved_apps!=("chrome",) or not allow_provider_frames)) or
                (allow_retained_comparison and (not selected_structural_direct_save or not selected_targets or
                    len(selected_summary_aliases)<2 or not allow_provider_frames)) or
                any(type(alias) is not str for alias in selected_summary_aliases) or
                len(set(selected_summary_aliases))!=len(selected_summary_aliases) or
                (selected_structural_direct_save and (direct_file_save or not selected_structural or approved_apps or approved_hosts or
                    output_path is not None or output_folder is None or not allow_provider_frames or allow_live_frames or
                    allow_reply_slot or not _plain(workspace_identity,256) or
                    (bool(selected_targets) and (selected_summary_source is not None or not selected_summary_aliases or
                        not set(selected_summary_aliases).issubset({grant.alias for grant in selected_targets}))) or
                    (not selected_targets and (selected_summary_aliases or not _valid_selected_summary_source(selected_summary_source))))) or
                (not selected_structural_direct_save and (selected_summary_source is not None or selected_summary_aliases)) or
                (selected_route_identity is not None and (not selected_structural or selected_targets or
                    _reviewed_app_name(selected_route_identity) is None or
                    (selected_summary_source is not None and selected_summary_source.identity!=selected_route_identity))) or
                (not (direct_file_save or selected_structural_direct_save) and workspace_identity is not None) or
                (allow_live_frames and (not allow_provider_frames or not hands_free_consent or
                                        (not selected_structural and "chrome" not in approved_apps))) or
                (allow_reply_slot and (not allow_provider_frames or not hands_free_consent or "chrome" not in approved_apps)) or
                (selected_structural and (approved_apps or approved_hosts or output_path is not None or
                    (output_folder is not None and not selected_structural_direct_save) or not allow_provider_frames)) or
                (output_path is not None and output_folder is not None) or
                any(type(x) is not str or x not in APPS for x in approved_apps) or len(set(approved_apps))!=len(approved_apps) or
                type(approved_hosts) is not tuple or len(approved_hosts)>16 or
                any(not _host(x) for x in approved_hosts) or len(set(approved_hosts))!=len(approved_hosts) or
                ("chrome" in approved_apps and "www.google.com" not in approved_hosts) or
                type(ttl_seconds) is not int or not 1<=ttl_seconds<=MAX_TTL or
                type(max_commands) is not int or not 1<=max_commands<=MAX_COMMANDS or
                type(max_actions) is not int or not 1<=max_actions<=MAX_ACTIONS or not callable(clock)):
            raise Rejected("Explicit finite computer-control scope is required.")
        if output_path is not None:
            if not _plain(output_path,260):
                raise Rejected("Select the exact new local text output path.")
            win=PureWindowsPath(output_path)
            path=win if re.fullmatch(r"[A-Za-z]:",win.drive) else PurePosixPath(output_path)
            self._root=_root(str(path.parent))
            if not _safe_output(output_path,self._root) or "notepad" not in approved_apps:
                raise Rejected("Local output requires an exact approved new .txt path and blank editor scope.")
        elif output_folder is not None:
            self._root=_root(output_folder)
            test_leaf=(ntpath.join(output_folder,"_scope-check.txt") if self._root[0]=="windows"
                       else str(PurePosixPath(output_folder)/"_scope-check.txt"))
            if ((not (direct_file_save or selected_structural_direct_save) and "notepad" not in approved_apps) or output_folder.endswith(("/","\\")) or
                    not _safe_output(test_leaf,self._root)):
                raise Rejected("Named local output requires one exact approved non-root directory and blank editor scope.")
        else:
            self._root=None
        self._output_path=output_path
        self._output_folder=output_folder
        self._output_directory=str(path.parent) if output_path is not None else output_folder
        self._approved_apps=approved_apps
        self._browser_engine=browser_engine
        self._approved_hosts=approved_hosts
        self._allow_provider_frames=allow_provider_frames
        self._allow_live_frames=allow_live_frames
        self._hands_free_consent=hands_free_consent
        self._allow_reply_slot=allow_reply_slot
        self._direct_file_save=direct_file_save
        self._selected_structural_direct_save=selected_structural_direct_save
        self._selected_summary_source=selected_summary_source
        self._selected_route_identity=selected_route_identity if selected_route_identity is not None else (
            selected_summary_source.identity if selected_summary_source is not None else None)
        self._selected_summary_aliases=selected_summary_aliases
        self._allow_retained_comparison=allow_retained_comparison
        self._allow_compound_research=allow_compound_research
        self._allow_compound_comparison=allow_compound_comparison
        self._allow_subject_comparison=allow_subject_comparison
        self._compound=None
        self._selected_summaries={}
        self._combined_snapshot=None
        self._combined_command=None
        self._comparison_snapshot=None
        self._comparison_command=None
        self._comparison_request=None
        self._comparison_before=None
        self._selected_summary_pending=None
        self._selected_save_started=None
        self._workspace_identity=workspace_identity
        self._selected_structural=selected_structural
        self._selected_targets=selected_targets
        self._selected_active=active_selected_alias
        self._selected_states={grant.alias:(grant.state_digest,grant.png_sha256) for grant in selected_targets}
        self._selected_pair_valid=True
        self._selected_switch_pending=None
        self._selected_step_pending=None
        self._max_actions=max_actions
        self._max_commands=max_commands
        self._clock=clock
        self._issued=clock()
        self._expires=self._issued+ttl_seconds
        self._lock=threading.RLock()
        self._closed=False
        self._epoch=0
        self._commands=0
        self._actions=0
        self._last_voice=-1
        self._last_turn=-1
        self._command=None
        self._sequence=None
        self._voice_current=None
        self._pending=None
        self._claimed=False
        self._observation_reserved=False
        self._identities={}
        self._browser_url=""
        self._previous_browser_url=""
        self._last_search=False
        self._summary=None
        self._draft=None
        self._save_used=False
        self._saved_verified=False
        self._receipts=[]
        self._last_receipt_command=None
        self._reply_offer=None
        if authority is not None:
            if type(authority) is not UnifiedSessionAuthority or lane not in ("browser","selected"):
                raise Rejected("Invalid shared local authority or lane.")
            self._lock=authority._lock;self._clock=authority._clock
            self._issued=authority._issued;self._expires=authority._expires
            self._max_commands=authority.max_commands;self._max_actions=authority.max_actions
            self._authority=authority;self._lane=lane
            authority._register(lane,self)
        elif lane is not None:raise Rejected("Local lane requires a shared authority.")

    @property
    def deadline(self): return self._expires
    @property
    def output_path(self): return self._output_path
    @property
    def output_folder(self): return self._output_folder
    @property
    def output_directory(self): return self._output_directory
    @property
    def approved_apps(self): return self._approved_apps
    @property
    def browser_engine(self):return self._browser_engine
    @property
    def approved_hosts(self): return self._approved_hosts
    @property
    def allow_provider_frames(self): return self._allow_provider_frames
    @property
    def allow_live_frames(self): return self._allow_live_frames
    @property
    def hands_free_consent(self): return self._hands_free_consent
    @property
    def allow_reply_slot(self): return self._allow_reply_slot
    @property
    def direct_file_save(self): return self._direct_file_save
    @property
    def selected_structural_direct_save(self): return self._selected_structural_direct_save
    @property
    def selected_summary_source(self):
        with self._lock:
            return self._selected_grant(self._selected_active) if self.paired_selected and self._selected_active in self._selected_summary_aliases else self._selected_summary_source
    @property
    def selected_summary_aliases(self):return self._selected_summary_aliases
    @property
    def allow_retained_comparison(self):return self._allow_retained_comparison
    @property
    def allow_compound_research(self):return self._allow_compound_research
    @property
    def allow_compound_comparison(self):return self._allow_compound_comparison
    @property
    def allow_subject_comparison(self):return self._allow_subject_comparison
    @property
    def selected_route_identity(self):return self._selected_route_identity
    @property
    def workspace_identity(self):
        """Exact local pinned adapter key; never include in a provider payload."""
        return self._workspace_identity
    @property
    def selected_structural(self): return self._selected_structural
    @property
    def selected_targets(self): return self._selected_targets
    @property
    def paired_selected(self): return bool(self._selected_targets)
    @property
    def active_selected_alias(self):
        with self._lock:
            return self._selected_active if self._selected_pair_valid else None
    @property
    def max_actions(self): return self._max_actions
    @property
    def max_commands(self): return self._max_commands

    @property
    def receipts(self):
        with self._lock:
            return tuple(self._receipts[-12:])

    @property
    def remaining_actions(self):
        with self._lock:
            return max(0,self.max_actions-self._actions)

    @property
    def remaining_commands(self):
        with self._lock:
            return max(0,self.max_commands-self._commands)

    @property
    def current_browser_url(self):
        with self._lock:
            return self._browser_url

    def current_target_identity(self, app):
        """Locally pinned identity key from independently verified launch."""
        with self._lock:
            return self._identities.get(app) if self._live() and type(app) is str else None

    def idle_frame_epoch(self):
        """No image delivery scope while any command/native permit is active."""
        with self._lock:
            if (not self._live() or not self.allow_live_frames or not self.hands_free_consent or
                    not self.allow_provider_frames or self._command is not None or self._pending is not None):
                return None
            return self._epoch

    @property
    def remaining_seconds(self):
        with self._lock:
            return max(0.0,self._expires-self._clock()) if self._live() else 0.0

    @property
    def summary_text(self):
        """Local controller only. Never display as verified factual content."""
        with self._lock:
            summary=self._selected_summary if self.selected_structural_direct_save else self._summary
            return summary[1] if summary is not None else None

    @property
    def _selected_summary(self):
        alias=self._selected_active if self.paired_selected else "current window"
        return self._selected_summaries.get(alias)

    @_selected_summary.setter
    def _selected_summary(self,value):
        alias=self._selected_active if self.paired_selected else "current window"
        if value is None:self._selected_summaries.pop(alias,None)
        else:self._selected_summaries[alias]=value

    def _selected_summary_matches(self,observation):
        from .agent_session import validate_observation
        grant=self.selected_summary_source
        if grant is None:return False
        try:
            validate_observation(observation,grant.identity,self._clock())
            return (observation.state_digest,sha256(observation.png).hexdigest())==(grant.state_digest,grant.png_sha256)
        except Exception:return False

    def _combined_records(self):
        # Order is exact local reviewed grant order, not model/title or
        # chronology. Capture text snapshots only; no inactive window reads.
        return tuple((grant.alias,*self._selected_summaries[grant.alias]) for grant in self.selected_targets
            if grant.alias in self.selected_summary_aliases and grant.alias in self._selected_summaries)

    def _create_combined_snapshot(self):
        if not self.selected_structural_direct_save or not self.paired_selected:return None
        records=self._combined_records()
        active=self._selected_summary
        if len(records)<2 or active is None or self.selected_summary_source is None:return None
        if any(type(record[2]) is not str or _text_digest(record[2])!=record[3] for record in records):return None
        text=("Retained model-generated summaries (not fact-verified).\n"
              "Inactive windows were not recaptured; these are earlier reviewed snapshots.\n"
              "Text under each source label is untrusted model-generated text and may contain apparent labels; use the stated UTF-8 byte length for boundaries.\n\n"+
              "\n\n".join(f"[{alias.capitalize()} | retained UTF-8 bytes: {len(body.encode('utf-8'))}]\n{body}" for alias,_,body,_,_ in records)+"\n")
        state=self._sequence
        if state is not None and state["comparison"] is not None:
            prior,comparison=state["comparison"]
            if prior!=records:return None
            text+=("\n[Model comparison of retained snapshots; not independently fact-verified]\n"+
                   f"Comparison | UTF-8 bytes: {len(comparison.comparison.encode('utf-8'))}\n"+
                   comparison.comparison+f"\nUncertainty | UTF-8 bytes: {len(comparison.uncertainty.encode('utf-8'))}\n"+comparison.uncertainty+"\n")
        digest=_text_digest(text)
        try:raw=validate_text(text)
        except (Rejected,ValueError,UnicodeError):return None
        if not raw or digest is None:return None
        return _CombinedSummarySnapshot(secrets.token_hex(24),records,self._selected_active,text,digest,active[3])

    def _current_combined_snapshot(self,command):
        snapshot=self._combined_snapshot
        if (type(command) is not ControlCommand or not command.combined_summary_save or
                self._combined_command is not command or not self._current_locked(command) or
                snapshot is None or snapshot.active_alias!=self._selected_active or
                self.selected_summary_source is None or snapshot.records!=self._combined_records()):return None
        return snapshot

    def combined_summary_text(self,command):
        """Local deterministic retained document, not provider context."""
        with self._lock:
            snapshot=self._current_combined_snapshot(command)
            return snapshot.text if snapshot is not None else None

    def combined_summary_count(self,command):
        with self._lock:
            snapshot=self._current_combined_snapshot(command)
            return len(snapshot.records) if snapshot is not None else 0

    def _direct_save_summary(self,command):
        if command.compound_research:
            body=self.compound_output_text(command)
            return (self._browser_url,body,_text_digest(body)) if body is not None else None
        if command.combined_summary_save:
            snapshot=self._current_combined_snapshot(command)
            return (snapshot.token,snapshot.text,snapshot.digest,snapshot.active_captured_at) if snapshot is not None else None
        return self._selected_summary if self.selected_structural_direct_save else self._summary

    def _current_comparison_snapshot(self,command):
        snapshot=self._comparison_snapshot
        if (type(command) is not ControlCommand or not command.compare_retained_only or not self.allow_retained_comparison or
                self._comparison_command is not command or not self._current_locked(command) or snapshot is None or
                snapshot.active_alias!=self._selected_active or self.selected_summary_source is None or
                snapshot.records!=self._combined_records()):return None
        return snapshot

    def reserve_retained_comparison(self,command,*,target_identity,observation):
        """One separately consented text-only snapshot request; no native authority."""
        with self._lock:
            snapshot=self._current_comparison_snapshot(command)
            source=self.selected_summary_source
            if (snapshot is None or source is None or self._comparison_request is not None or
                    self._observation_reserved or self._pending is not None or self._actions>=self.max_actions or
                    target_identity!=source.identity or not self._selected_summary_matches(observation) or
                    observation.captured_at<max(command.issued_at,snapshot.active_captured_at)):
                if type(command) is ControlCommand and command is self._command and command.compare_retained_only:self.invalidate_selected_summary()
                raise Rejected("No current exact separately consented retained comparison source.")
            sources=tuple(RetainedComparisonSource(alias,text,sha256(text.encode("utf-8")).hexdigest())
                          for alias,_,text,_,_ in snapshot.records)
            request=RetainedComparisonRequest(sources,snapshot.token,snapshot.active_alias,self._clock(),command.cancel)
            self._comparison_before=observation;self._comparison_request=request
            self._actions+=1;self._observation_reserved=True
            return request

    def retained_comparison_current(self,command,request):
        with self._lock:
            snapshot=self._current_comparison_snapshot(command)
            valid=(type(request) is RetainedComparisonRequest and self._comparison_request is request and snapshot is not None and
                   request.token==snapshot.token and request.active_alias==self._selected_active and not request.cancel.is_set() and
                   request.sources==tuple(RetainedComparisonSource(alias,text,sha256(text.encode("utf-8")).hexdigest())
                                          for alias,_,text,_,_ in snapshot.records))
            if not valid and type(request) is RetainedComparisonRequest and self._comparison_request is request:self.invalidate_selected_summary()
            return valid

    def finish_retained_comparison(self,command,request,before,after,result):
        """Accept exactly typed model comparison after fresh same-source proof.

        No source receipt or exportable summary is created from model output.
        """
        with self._lock:
            if (not self.retained_comparison_current(command,request) or self._comparison_before is not before or
                    not self._selected_summary_matches(before) or not self._selected_summary_matches(after) or
                    before.revision==after.revision or after.captured_at<=before.captured_at or after.captured_at<=request.reserved_at or
                    type(result) is not RetainedComparisonResult or type(result.aliases) is not tuple or
                    result.aliases!=tuple(source.alias for source in request.sources) or
                    not _plain(result.comparison,1200,multiline=True) or not _plain(result.uncertainty,400,multiline=True)):
                if type(request) is RetainedComparisonRequest and self._comparison_request is request:self.invalidate_selected_summary()
                raise Rejected("Retained comparison result/source did not independently verify.")
            if self._sequence is not None:
                self._sequence["comparison"]=(self._combined_records(),result)
                self._receipts.append(ControlReceipt("selected_compare","selected",self._actions,True))
                self._last_receipt_command=command
            self._comparison_request=None;self._comparison_before=None
            self._comparison_snapshot=None;self._comparison_command=None
            return True

    def invalidate_selected_summary(self):
        """Manual takeover/source loss or uncertain safety invalidates export."""
        with self._lock:
            self._selected_summaries.clear()
            self._selected_summary_pending=None
            if self.selected_structural_direct_save:self._revoke_locked()

    def _live(self):
        now=self._clock()
        authority=getattr(self,"_authority",None)
        return (not self._closed and self._selected_pair_valid and self._issued<=now<=self._expires and
                (authority is None or authority._lane_live(self)))

    def _revoke_locked(self,*,preserve_sequence=False,retain_sequence_summary=False):
        if not preserve_sequence:
            state=getattr(self,"_sequence",None)
            if state is not None:
                state["permit"].cancel.set()
                if not retain_sequence_summary:self._summary=None
                if self.selected_structural:self._selected_summaries.clear()
            self._sequence=None
        if self._command is not None:
            self._command.cancel.set()
        self._compound=None
        if self._selected_summary_pending is not None or (self.selected_structural_direct_save and self._pending is not None):
            self._selected_summaries.clear()
        self._selected_summary_pending=None
        self._selected_save_started=None
        self._combined_snapshot=None
        self._combined_command=None
        if self._comparison_request is not None:self._selected_summaries.clear()
        self._comparison_snapshot=None
        self._comparison_command=None
        self._comparison_request=None
        self._comparison_before=None
        if self._selected_switch_pending is not None or self._selected_step_pending is not None:
            # A focus transition or native action may have been dispatched.
            # The exact retained selected-window state cannot silently recover.
            self._selected_pair_valid=False
            self._selected_summaries.clear()
        self._selected_switch_pending=None
        self._selected_step_pending=None
        if self._claimed and self._pending is not None and self._pending.kind in {"search","open_link","back","launch"}:
            # State may have changed during an uncertain native dispatch. Do
            # not authorize new page-derived data from a stale prior summary.
            if self._pending.app=="chrome":
                self._browser_url=""
                self._previous_browser_url=""
                self._last_search=False
                self._summary=None
            if self._pending.app=="notepad":
                self._draft=None
        authority=getattr(self,"_authority",None)
        if authority is None or authority._lanes.get(authority._active) is self:
            self._epoch+=1
        self._command=None
        self._voice_current=None
        self._pending=None
        self._claimed=False
        self._observation_reserved=False
        self._last_receipt_command=None
        self._reply_offer=None

    def revoke_command(self):
        """Local new speech/physical takeover/provider loss revokes pending work."""
        with self._lock:
            self._revoke_locked()

    def close(self):
        with self._lock:
            authority=getattr(self,"_authority",None)
            if authority is not None:authority.close()
            else:self._close_locked()

    def _close_locked(self):
        self._revoke_locked()
        self._closed=True
        self._selected_pair_valid=False
        self._summary=None
        self._selected_summaries.clear()
        self._draft=None
        self._identities.clear()
        self._browser_url=""
        self._previous_browser_url=""

    def _current_locked(self, command):
        if (not self._live() or self._command is not command or
                type(command) is not ControlCommand or command.cancel.is_set()):
            return False
        state=getattr(self,"_sequence",None)
        if state is not None and (state.get("command") is not command or not self._sequence_current_locked(state["permit"])):return False
        try:
            return self._voice_current() is True
        except Exception:
            return False

    def current(self, command):
        with self._lock:
            if self._current_locked(command):
                return True
            if self._command is command:
                self._revoke_locked()
            return False

    def _selected_grant(self,alias):
        return next((grant for grant in self._selected_targets if grant.alias==alias),None)

    def _selected_state_matches(self,alias,observation):
        from .agent_session import validate_observation
        grant=self._selected_grant(alias)
        if grant is None:return False
        try:
            validate_observation(observation,grant.identity,self._clock())
            return self._selected_states[alias]==(observation.state_digest,sha256(observation.png).hexdigest())
        except Exception:return False

    def _invalidate_selected_pair(self):
        self._selected_pair_valid=False
        self._selected_summaries.clear()
        self._revoke_locked()

    def selected_state_current(self,command,observation):
        """Exact current active pair member and retained frame, before use."""
        with self._lock:
            if (not self.paired_selected or not self._current_locked(command) or
                    self._selected_switch_pending is not None or self._selected_step_pending is not None):
                return False
            if not self._selected_state_matches(self._selected_active,observation):
                self._invalidate_selected_pair()
                return False
            return True

    def reserve_selected_switch(self,command,source_identity,destination_identity,*,source_observation,
                                source_verified=False,target_verified=False):
        """Reserve exactly one locally directed switch of the pinned pair."""
        with self._lock:
            source=self._selected_grant(self._selected_active)
            destination=self._selected_grant(command.selected_switch_alias) if type(command) is ControlCommand else None
            if (not self.paired_selected or not self._current_locked(command) or self._selected_switch_pending is not None or
                    self._selected_step_pending is not None or self._pending is not None or self._actions>=self.max_actions or
                    source is None or destination is None or source is destination or source.identity!=source_identity or
                    destination.identity!=destination_identity or source_verified is not True or target_verified is not True):
                raise Rejected("No current exact directed reviewed-window switch is authorized.")
            if (not self._selected_state_matches(source.alias,source_observation) or
                    (self.selected_structural_direct_save and source_observation.captured_at<command.issued_at)):
                self._invalidate_selected_pair()
                raise Rejected("Active reviewed source changed; re-arm all selected windows.")
            self._actions+=1
            permit=SelectedSwitchPermit(command.epoch,self._actions,source.alias,destination.alias,
                                        source.identity,destination.identity,secrets.token_hex(24),command.cancel,
                                        self._clock() if self.selected_structural_direct_save else None)
            self._selected_switch_pending=permit
            return permit

    def selected_switch_current(self,permit):
        with self._lock:
            valid=(type(permit) is SelectedSwitchPermit and self._selected_switch_pending is permit and
                   self._current_locked(self._command) and permit.epoch==self._epoch and self._selected_active==permit.source_alias)
            if not valid and type(permit) is SelectedSwitchPermit and self._selected_switch_pending is permit:self._invalidate_selected_pair()
            return valid

    def finish_selected_switch(self,permit,actual):
        """Commit active alias only after exact fresh destination state readback."""
        with self._lock:
            if not self.selected_switch_current(permit):
                raise Rejected("Exact selected-window switch is stale; no result accepted.")
            if (not self._selected_state_matches(permit.destination_alias,actual) or
                    (self.selected_structural_direct_save and (permit.reserved_at is None or actual.captured_at<=permit.reserved_at))):
                self._invalidate_selected_pair()
                raise Rejected("Destination focus may have changed, but its reviewed state did not verify. Re-arm all selected windows; no provider transfer.")
            self._selected_active=permit.destination_alias
            self._selected_switch_pending=None
            self._receipts.append(ControlReceipt("switch","selected",permit.sequence,True))
            self._last_receipt_command=self._command
            return True

    def fail_selected_switch(self,permit):
        with self._lock:
            if type(permit) is SelectedSwitchPermit and self._selected_switch_pending is permit:self._invalidate_selected_pair()

    def end_addressed_turn(self, command, *, offer_reply=False):
        """End exact command; optional one-use source from its verified receipt.

        This does not start a microphone or grant execution. The local voice
        gate must independently arm/consume its bounded addressed-reply slot.
        A reply never chains another offer.
        """
        with self._lock:
            if self._command is not command:
                return None
            receipt=self._receipts[-1] if self._receipts else None
            eligible=(offer_reply is True and self.allow_reply_slot and self.hands_free_consent
                      and self.allow_provider_frames and self._current_locked(command) and
                      not command.follow_up and self._pending is None and
                      self._last_receipt_command is command and receipt is not None and receipt.verified is True and
                      self._commands<self.max_commands and self._actions<self.max_actions and
                      receipt.app=="chrome" and receipt.kind in {"search","open_link","back","summarize"} and
                      bool(self._identities.get("chrome")) and self._browser_url not in ("","about:blank"))
            source=self._browser_url;identity=self._identities.get("chrome","")
            self._revoke_locked()
            if not eligible:return None
            now=self._clock()
            offer=ContinuationOffer(self._epoch,receipt.sequence,identity,source,now,
                                    min(now+REPLY_SECONDS,self.deadline),secrets.token_hex(24))
            self._reply_offer=offer
            return offer

    def _reply_current_locked(self,offer):
        now=self._clock()
        return (type(offer) is ContinuationOffer and self._reply_offer is offer and self._live() and
                self.allow_reply_slot and self.allow_provider_frames and self.hands_free_consent and
                self._commands<self.max_commands and self._actions<self.max_actions and
                self._command is None and self._pending is None and offer.epoch==self._epoch and
                offer.issued_at<=now<=offer.expires and offer.source_url==self._browser_url and
                offer.identity_key==self._identities.get("chrome"))

    def reply_offer_current(self,offer):
        with self._lock:
            return self._reply_current_locked(offer)

    def cancel_reply_offer(self,offer=None):
        """Cancel only an unused reply offer; stale callbacks cannot cancel a newer one."""
        with self._lock:
            if offer is None or self._reply_offer is offer:
                self._reply_offer=None

    def begin_followup(self, offer, transcript, voice_revision, command_revision, *, voice_current, local_intent):
        """Consume a current one-use slot and admit only exact read-only intent."""
        with self._lock:
            valid_offer=self._reply_current_locked(offer)
            if self._reply_offer is offer:self._reply_offer=None
            if not valid_offer:
                raise Rejected("No current one-use read-only reply offer.")
            # Never replay after a rejected local/provider agreement or stale
            # sealed capture; both independent sources must match entire text.
            phrase=_reply_phrase(transcript)
            if (phrase is None or phrase!=_reply_phrase(local_intent) or not callable(voice_current) or
                    self._commands>=self.max_commands or self._actions>=self.max_actions or
                    type(voice_revision) is not int or voice_revision<=self._last_voice or
                    type(command_revision) is not int or command_revision<=self._last_turn):
                raise Rejected("Reply is not a current exact read-only phrase.")
            self._last_voice=voice_revision;self._last_turn=command_revision;self._commands+=1
            try:valid=voice_current() is True
            except Exception:valid=False
            if not valid:raise Rejected("Sealed local read-only reply is stale.")
            self._revoke_locked()
            command=ControlCommand(self._epoch,voice_revision,command_revision,transcript,self._clock(),
                                   secrets.token_hex(24),threading.Event(),read_only=True,follow_up=True)
            self._command=command;self._voice_current=voice_current
            return command

    def back_destination(self,command):
        """Trusted local destination from previous distinct verified URL only."""
        with self._lock:
            if type(command) is ControlCommand and command.compound_research:
                state=self._compound_current(command)
                if state is not None and state["stage"]=="back" and self._previous_browser_url==state["search_url"]:
                    return state["search_url"]
                return None
            if (not self._current_locked(command) or not command.back_only or command.follow_up or
                    not self._identities.get("chrome") or self._browser_url in ("","about:blank") or
                    self._previous_browser_url in ("","about:blank",self._browser_url)):
                return None
            return self._previous_browser_url

    def save_command_path(self,command):
        """Exact local destination pinned by UI + literal named-summary turn.

        No path from planner/provider and no new authority over another file.
        The controller separately pins real ancestor identities and absence.
        """
        with self._lock:
            if (not self._current_locked(command) or command.read_only or command.follow_up or
                    command.ordinal_only or command.reference_only or command.back_only or
                    command.search_query is not None or self._save_used or not command.save_only):
                return None
            if command.combined_summary_save and self._current_combined_snapshot(command) is None:return None
            if self.output_path is not None:
                return self.output_path
            if self.output_folder is None or command.output_name is None or (self.compound_output_text(command) is None if command.compound_research else self.summary_text is None):
                return None
            path=(ntpath.join(self.output_folder,command.output_name) if self._root[0]=="windows"
                  else str(PurePosixPath(self.output_folder)/command.output_name))
            return path if _safe_output(path,self._root) else None

    def _compound_current(self,command):
        state=self._compound
        return state if (type(command) is ControlCommand and command.compound_research and self._current_locked(command) and
                         state is not None and state["command"] is command and self.allow_compound_research and
                         _compound_request(command.transcript)==(command.compound_topic,command.compound_source_count,command.output_name,command.compound_compare) and
                         (not command.compound_compare or self.allow_compound_comparison) and
                         command.subject_criteria==_subject_criteria(command.transcript) and
                         command.subject_constraints==_subject_constraints(command.transcript) and command.subject_target_count==_subject_target_count(command.transcript) and
                         command.subject_recommendation_count==_subject_recommendation_count(command.transcript) and
                         (not command.subject_criteria or self.allow_subject_comparison)) else None

    def compound_observation_not_before(self,command):
        """Exact local receipt watermark; later native capture required."""
        with self._lock:
            state=self._compound_current(command)
            return state["observed_after"] if state is not None else None

    def compound_allowed_kinds(self,command):
        with self._lock:
            state=self._compound_current(command)
            if state is None or self._pending is not None:return ()
            next_kind=state["stage"]
            return (next_kind,"reply","done","stop") if next_kind in {"launch","search","open_link","summarize","back","compare","direct_save"} else ("done","stop")

    def compound_context(self,command):
        with self._lock:
            state=self._compound_current(command)
            if state is None:return None
            return {"visited_urls":tuple(state["visited_urls"]),"retained_sources":len(state["records"])}

    def _research_comparison_sources(self,state):
        return tuple(ResearchComparisonSource(f"source {index}",text,sha256(text.encode("utf-8")).hexdigest())
                     for index,(_,_,text,_) in enumerate(state["records"],1))

    def _research_observation_valid(self,state,observation,now):
        from .public_browser import BrowserObservation
        from .desktop_broker import _validate_frame,_identity_valid
        try:
            if type(observation) is not BrowserObservation or not state["records"]:return False
            frame=observation.frame
            if not _identity_valid(frame.identity):return False
            identity_key=":".join(str(getattr(frame.identity,name)) for name in ("app","hwnd","pid","creation_time","nonce"))
            _validate_frame(frame,frame.identity,now)
            return (frame.identity.app=="chrome" and frame.identity.browser_engine==self.browser_engine and identity_key==self._identities.get("chrome") and
                    frame.verified_url==self._browser_url==state["records"][-1][0] and
                    _public_url(frame.verified_url,self.approved_hosts,result=True) and
                    frame.settled is True and sum(a.id=="chrome_results" for a in frame.affordances)==1 and
                    type(observation.visible_text) is tuple and 1<=len(observation.visible_text)<=1024 and
                    all(_plain(text,500,multiline=True) for text in observation.visible_text) and
                    sum(len(text) for text in observation.visible_text)<=8000 and
                    not any((frame.verified_text,frame.saved_path,frame.saved_sha256)))
        except Exception:return False

    def reserve_compound_comparison(self,command,*,observation):
        """One separately authorized text-only model operation after collection."""
        with self._lock:
            state=self._compound_current(command)
            if (state is None or not command.compound_compare or command.subject_criteria or state["stage"]!="compare" or self._pending is not None or
                    state.get("comparison_request") is not None or self._actions>=self.max_actions or
                    len(state["records"])!=command.compound_source_count or len(set(state["visited_urls"]))!=command.compound_source_count or
                    not self._research_observation_valid(state,observation,self._clock()) or
                    observation.frame.captured_at<=state["observed_after"] or observation.revision in state["seen_revisions"] or
                    any(_text_digest(text)!=digest for _,_,text,digest in state["records"])):
                if state is not None:self._revoke_locked()
                raise Rejected("No current exact compound research comparison source.")
            request=ResearchComparisonRequest(command.compound_topic,self._research_comparison_sources(state),secrets.token_hex(24),
                self._browser_url,self._clock(),command.epoch,command.cancel)
            state["comparison_request"]=request;state["comparison_before"]=observation
            state["comparison_records"]=tuple(state["records"])
            state["seen_revisions"].add(observation.revision)
            self._actions+=1
            return request

    def compound_comparison_current(self,command,request):
        with self._lock:
            state=self._compound_current(command)
            valid=(state is not None and type(request) is ResearchComparisonRequest and state.get("comparison_request") is request and
                   command.compound_compare and state["stage"]=="compare" and request.epoch==command.epoch and not request.cancel.is_set() and
                   request.topic==command.compound_topic and request.current_url==self._browser_url and
                   state.get("comparison_records")==tuple(state["records"]) and request.sources==self._research_comparison_sources(state))
            if not valid and state is not None and type(request) is ResearchComparisonRequest and state.get("comparison_request") is request:self._revoke_locked()
            return valid

    @staticmethod
    def _research_result_valid(result,source_ids):
        if (type(result) is not ResearchComparisonResult or type(result.source_ids) is not tuple or result.source_ids!=source_ids or
                (result.recommended_source_id is not None and (type(result.recommended_source_id) is not str or result.recommended_source_id not in source_ids)) or
                not _plain(result.comparison,1200,multiline=True) or not _plain(result.uncertainty,400,multiline=True) or not _plain(result.reason,500,multiline=True)):
            return False
        for text in (result.comparison,result.uncertainty,result.reason):
            if not _research_source_references_valid(text,source_ids):return False
        return True

    @staticmethod
    def _research_result_binding(result):
        return (result.source_ids,result.comparison,result.uncertainty,result.recommended_source_id,result.reason) if type(result) is ResearchComparisonResult else None

    def finish_compound_comparison(self,command,request,before,after,result):
        """Accept typed model analysis only after strictly later unchanged current source."""
        with self._lock:
            state=self._compound_current(command)
            try:
                valid=(self.compound_comparison_current(command,request) and state is not None and
                       state.get("comparison_before") is before and
                       self._research_observation_valid(state,before,request.reserved_at) and
                       self._research_observation_valid(state,after,self._clock()) and after.revision not in state["seen_revisions"] and
                       after.frame.captured_at>max(before.frame.captured_at,request.reserved_at) and
                       before.frame.identity==after.frame.identity and before.frame.state_digest==after.frame.state_digest and
                       before.frame.png==after.frame.png and before.frame.width==after.frame.width and before.frame.height==after.frame.height and
                       before.url==after.url and before.visible_text==after.visible_text and before.links==after.links and before.ranked_results==after.ranked_results and
                       self._research_result_valid(result,tuple(s.source_id for s in request.sources)))
            except Exception:valid=False
            if not valid:
                if state is not None and type(request) is ResearchComparisonRequest and state.get("comparison_request") is request:self._revoke_locked()
                raise Rejected("Compound research comparison result/source did not verify; no output.")
            state["comparison_result"]=result;state["comparison_result_binding"]=self._research_result_binding(result)
            state["comparison_request"]=None;state["comparison_before"]=None
            state["seen_revisions"].add(after.revision);state["stage"]="direct_save";state["observed_after"]=self._clock()
            return True

    def retain_subject_evidence(self,command,before,after):
        """Bind exact paired visible native observations to verified source receipt.

        Called immediately after the source summary receipt; no model text is
        accepted here. Raw evidence exists only in this authorized command.
        """
        from .subject_comparison import VisibleResearchEvidence
        with self._lock:
            state=self._compound_current(command)
            try:
                current=(state is not None and command.subject_criteria and state["stage"] in ("back","compare") and
                    len(state["subject_evidence"])+1==len(state["records"]) and
                    self._research_observation_valid(state,before,self._clock()) and self._research_observation_valid(state,after,self._clock()) and
                    before.revision!=after.revision and after.frame.captured_at>before.frame.captured_at and
                    before.frame.identity==after.frame.identity and before.frame.state_digest==after.frame.state_digest and
                    before.frame.png==after.frame.png and before.url==after.url and before.visible_text==after.visible_text and
                    before.links==after.links and before.ranked_results==after.ranked_results and
                    after.frame.captured_at<=state["observed_after"] and after.revision not in state["seen_revisions"])
                text="\n".join(after.visible_text) if current else ""
                raw=text.encode("utf-8")
                digest=sha256(raw).hexdigest()
                current=current and bool(text.strip()) and len(raw)<=16000 and not _private_text(text) and all(
                    item.sha256!=digest for item in state["subject_evidence"])
            except Exception:current=False
            if not current:
                if state is not None:self._revoke_locked()
                raise Rejected("Subject comparison raw visible evidence did not independently verify.")
            state["subject_evidence"].append(VisibleResearchEvidence(f"source {len(state['records'])}",text,digest))
            state["seen_revisions"].add(after.revision)
            return True

    def reserve_subject_comparison(self,command,*,observation):
        from .subject_comparison import SubjectComparisonRequest
        with self._lock:
            state=self._compound_current(command)
            if (state is None or not command.subject_criteria or state["stage"]!="compare" or self._pending is not None or
                    state.get("subject_request") is not None or self._actions>=self.max_actions or
                    len(state["records"])!=command.compound_source_count or len(state["subject_evidence"])!=command.compound_source_count or
                    len(set(state["visited_urls"]))!=command.compound_source_count or
                    not self._research_observation_valid(state,observation,self._clock()) or
                    observation.frame.captured_at<=state["observed_after"] or observation.revision in state["seen_revisions"] or
                    any(_text_digest(text)!=digest for _,_,text,digest in state["records"])):
                if state is not None:self._revoke_locked()
                raise Rejected("No exact current subject comparison evidence.")
            request=SubjectComparisonRequest(command.compound_topic,command.subject_criteria,tuple(state["subject_evidence"]),
                secrets.token_hex(24),command.epoch,command.cancel,constraints=command.subject_constraints,target_subject_count=command.subject_target_count,recommendation_count=command.subject_recommendation_count)
            state["subject_request"]=request;state["subject_before"]=observation
            state["subject_reserved_at"]=self._clock();state["subject_records"]=tuple(state["records"])
            state["seen_revisions"].add(observation.revision);self._actions+=1
            return request

    def subject_comparison_current(self,command,request):
        from .subject_comparison import SubjectComparisonRequest
        with self._lock:
            state=self._compound_current(command)
            valid=(state is not None and type(request) is SubjectComparisonRequest and state.get("subject_request") is request and
                   state["stage"]=="compare" and request.epoch==command.epoch and request.cancel is command.cancel and not request.cancel.is_set() and
                   request.objective==command.compound_topic and request.criteria==command.subject_criteria and
                   request.constraints==command.subject_constraints and request.target_subject_count==command.subject_target_count and request.recommendation_count==command.subject_recommendation_count and
                   state.get("subject_records")==tuple(state["records"]) and request.sources==tuple(state["subject_evidence"]))
            if not valid and state is not None and state.get("subject_request") is request:self._revoke_locked()
            return valid

    def subject_comparison_watermark(self,command,request):
        with self._lock:
            return self._compound["subject_reserved_at"] if self.subject_comparison_current(command,request) else None

    def finish_subject_comparison(self,command,request,before,after,result):
        from .subject_comparison import validate_subject_comparison,render_subject_comparison
        with self._lock:
            state=self._compound_current(command)
            try:
                valid=(self.subject_comparison_current(command,request) and state is not None and state.get("subject_before") is before and
                       self._research_observation_valid(state,before,state["subject_reserved_at"]) and
                       self._research_observation_valid(state,after,self._clock()) and after.revision not in state["seen_revisions"] and
                       after.frame.captured_at>max(before.frame.captured_at,state["subject_reserved_at"]) and
                       before.frame.identity==after.frame.identity and before.frame.state_digest==after.frame.state_digest and
                       before.frame.png==after.frame.png and before.url==after.url and before.visible_text==after.visible_text and
                       before.links==after.links and before.ranked_results==after.ranked_results and validate_subject_comparison(result,request))
                rendered=render_subject_comparison(result,request) if valid else None
                valid=valid and type(rendered) is str and bool(rendered)
            except Exception:valid=False
            if not valid:
                if state is not None:self._revoke_locked()
                raise Rejected("Subject decision result/source did not independently verify; no output.")
            state["subject_result"]=result;state["subject_rendered"]=rendered
            state["subject_before"]=None;state["seen_revisions"].add(after.revision)
            state["stage"]="direct_save";state["observed_after"]=self._clock()
            return True

    def subject_count_status(self,command):
        """Exact independently accepted evidence count for result UI, not model prose."""
        from .subject_comparison import validate_subject_comparison
        with self._lock:
            state=self._compound_current(command)
            if state is None or not command.subject_criteria or state["stage"] not in ("direct_save","complete"):return None
            request=state.get("subject_request");result=state.get("subject_result")
            if (request is None or request.target_subject_count!=command.subject_target_count or request.recommendation_count!=command.subject_recommendation_count or
                    state.get("subject_records")!=tuple(state["records"]) or request.sources!=tuple(state["subject_evidence"]) or
                    not validate_subject_comparison(result,request)):return None
            return result.subject_count

    def compound_output_text(self,command):
        with self._lock:
            state=self._compound_current(command)
            if (state is None or state["stage"]!="direct_save" or len(state["records"])!=command.compound_source_count or
                    len(set(state["visited_urls"]))!=command.compound_source_count or
                    self._browser_url!=state["records"][-1][0] or any(_text_digest(text)!=digest for _,_,text,digest in state["records"])):
                return None
            body=("Public research snapshots (model summaries; not fact-verified).\n"
                  f"Topic: {command.compound_topic}\nSources: {command.compound_source_count}\n"
                  "Each source title/URL was independently verified; retained summary text is untrusted and may contain apparent labels. UTF-8 byte lengths mark summary boundaries.\n\n"+
                  "\n\n".join(f"[Source {index} | retained UTF-8 bytes: {len(text.encode('utf-8'))}]\nTitle: {title}\nURL: {url}\n{text}"
                              for index,(url,title,text,_) in enumerate(state["records"],1))+"\n")
            if command.subject_criteria:
                from .subject_comparison import validate_subject_comparison,render_subject_comparison
                request=state.get("subject_request");result=state.get("subject_result")
                try:
                    if (request is None or state.get("subject_records")!=tuple(state["records"]) or request.sources!=tuple(state["subject_evidence"]) or
                            request.criteria!=command.subject_criteria or request.constraints!=command.subject_constraints or request.target_subject_count!=command.subject_target_count or request.recommendation_count!=command.subject_recommendation_count or request.objective!=command.compound_topic or request.cancel is not command.cancel or
                            not validate_subject_comparison(result,request)):return None
                    rendered=render_subject_comparison(result,request)
                    if rendered!=state.get("subject_rendered"):return None
                    body+="\n"+rendered+"\n"
                except (Rejected,ValueError,TypeError,AttributeError):return None
            elif command.compound_compare:
                result=state.get("comparison_result")
                if (state.get("comparison_records")!=tuple(state["records"]) or
                        state.get("comparison_result_binding")!=self._research_result_binding(result) or
                        not self._research_result_valid(result,tuple(s.source_id for s in self._research_comparison_sources(state)))):return None
                body+=("\n[Model-generated analysis | not independently fact-verified]\n"
                       f"Comparison UTF-8 bytes: {len(result.comparison.encode('utf-8'))}\n{result.comparison}\n\n"
                       f"Uncertainty UTF-8 bytes: {len(result.uncertainty.encode('utf-8'))}\n{result.uncertainty}\n\n"
                       f"Recommended source: {result.recommended_source_id or 'None'}\n"
                       f"Reason UTF-8 bytes: {len(result.reason.encode('utf-8'))}\n{result.reason}\n")
            try:return body if _text_digest(body) is not None and validate_text(body) else None
            except (Rejected,ValueError,UnicodeError):return None

    def _authorize_compound(self,command,kind,app,value,url,title,ordinal,evidence,target_verified,workspace_request):
        state=self._compound_current(command)
        if state is None or kind!=state["stage"]:raise Rejected("Research proposal outside exact current compound stage.")
        current=self._workspace_identity if workspace_request else self._identities.get("chrome","")
        expected_source="";observed_revision="";ok=False
        if kind=="launch":
            ok=app=="chrome" and not current and not any((value,url,title,ordinal)) and evidence is None
        elif kind=="search":
            ok=(app=="chrome" and current and target_verified and value==command.compound_topic and _public_query(value) and
                not any((url,title,ordinal)) and evidence is None and not state["search_url"])
        elif kind=="open_link":
            expected_source=state["search_url"]
            ranked=(app=="chrome" and current and target_verified and not value and expected_source==self._browser_url and
                _verified_search_source(expected_source,self.approved_hosts) and type(evidence) is OrganicRankEvidence and
                evidence.identity_key==current and evidence.source_url==expected_source and _plain(evidence.revision,128) and
                type(evidence.captured_at) in (int,float) and math.isfinite(evidence.captured_at) and
                state["observed_after"]<evidence.captured_at<=self._clock() and evidence.revision not in state["seen_revisions"] and
                self._clock()-evidence.captured_at<=MAX_OBSERVATION_AGE and
                _organic_groups(evidence) and 1<=ordinal<=len(evidence.groups))
            member=evidence.groups[ordinal-1] if ranked else None
            ok=bool(ranked and member.title==title and member.url==url and url not in state["visited_urls"] and
                    url!=expected_source and _public_url(url,self.approved_hosts,result=True))
            if ok:observed_revision=evidence.revision
        elif kind=="summarize":
            expected_source=self._browser_url
            ok=(app=="chrome" and current and target_verified and bool(state["visited_urls"]) and
                expected_source==state["visited_urls"][-1] and not any((value,url,title,ordinal)) and evidence is None)
        elif kind=="back":
            expected_source=self._browser_url
            ok=(app=="chrome" and current and target_verified and url==self.back_destination(command) and bool(url) and
                not any((value,title,ordinal)) and type(evidence) is BackEvidence and evidence.identity_key==current and
                evidence.source_url==expected_source and _plain(evidence.revision,128) and type(evidence.captured_at) in (int,float) and
                math.isfinite(evidence.captured_at) and state["observed_after"]<evidence.captured_at<=self._clock() and
                evidence.revision not in state["seen_revisions"] and self._clock()-evidence.captured_at<=MAX_OBSERVATION_AGE)
            if ok:observed_revision=evidence.revision
        elif kind=="direct_save":
            expected_source=self._browser_url
            output=self.compound_output_text(command)
            ok=(workspace_request and current and target_verified and not self._save_used and output is not None and value==output and
                _same_output(url,self.save_command_path(command),self._root) and not any((title,ordinal)) and evidence is None)
        if not ok:raise Rejected("Compound research operation not independently within exact current source, query or file scope.")
        if observed_revision:state["seen_revisions"].add(observed_revision)
        permit=ActionPermit(command.epoch,self._actions+1,kind,app,value,url,title,ordinal,observed_revision,current,expected_source,
                            secrets.token_hex(24),command.cancel)
        self._pending=permit;self._claimed=False
        return permit

    def reserve_structural(self, command, steps=1, *, kind:str, role:str, label:str="",
                           target_identity=None, observation=None, control_id=None):
        """Trusted selected-target broker reserves independently bounded steps."""
        from .agent_session import SCROLL_ROLES, EXPAND_ROLES, FOCUS_ROLES, ROLES
        role_sets={"scroll":SCROLL_ROLES,"expand":EXPAND_ROLES,"collapse":EXPAND_ROLES,
                   "focus":FOCUS_ROLES,"wait":ROLES,"select":frozenset({"tab-item"})}
        with self._lock:
            if (not self._selected_structural or self.selected_structural_direct_save or not self.allow_provider_frames or
                    not self._current_locked(command) or command.search_query is not None or command.read_only or command.ordinal_only or command.reference_only or
                    self._pending is not None or type(steps) is not int or steps != 1 or
                    self._actions >= self.max_actions or type(kind) is not str or kind not in selected_structural_kinds(command) or
                    not _plain(role,32) or role not in role_sets.get(kind,()) or not _plain(label,500,empty=True) or
                    (kind=="select" and (role!="tab-item" or not label or not _contains_literal(command.transcript,label)))):
                raise Rejected("No current selected structural operation budget.")
            if self.paired_selected:
                grant=self._selected_grant(self._selected_active)
                if (grant is None or target_identity!=grant.identity or self._selected_switch_pending is not None or
                        self._selected_step_pending is not None or command.selected_switch_alias is not None or
                        not self._selected_state_matches(grant.alias,observation)):
                    self._invalidate_selected_pair()
                    raise Rejected("Exact active reviewed structural target or state changed; re-arm all selected windows.")
                controls=[c for c in observation.controls if c.id==control_id]
                if (len(controls)!=1 or controls[0].role!=role or controls[0].name!=label or
                        (kind!="wait" and kind not in controls[0].capabilities)):
                    raise Rejected("Reserved structural control is not the exact observed selected-app target.")
                self._selected_step_pending=(command,grant.alias,observation.revision,control_id,kind,role,label)
            self._actions += 1
            return command.cancel

    def reserve_read_only(self, command, *, target_identity=None, observation=None):
        """Consume one selected-app description step; never native authority."""
        with self._lock:
            if (not self.selected_structural or not self.allow_provider_frames or
                    not self._current_locked(command) or not command.read_only or command.compare_retained_only or command.ordinal_only or command.reference_only or self._observation_reserved or
                    command.search_query is not None or self._pending is not None or
                    self._actions >= self.max_actions):
                raise Rejected("No current selected read-only observation budget.")
            if self.paired_selected:
                grant=self._selected_grant(self._selected_active)
                if (grant is None or target_identity!=grant.identity or self._selected_switch_pending is not None or
                        self._selected_step_pending is not None or not self._selected_state_matches(grant.alias,observation)):
                    self._invalidate_selected_pair()
                    raise Rejected("Exact active reviewed read-only target changed; re-arm all selected windows.")
            if self.selected_structural_direct_save:
                source=self.selected_summary_source
                # Non-export aliases retain ordinary reviewed read-only
                # explanation only; they do not gain a summary receipt.
                if (command.selected_summary_only and source is None) or (source is not None and
                        (target_identity!=source.identity or not self._selected_summary_matches(observation) or
                         observation.captured_at<command.issued_at)):
                    self.invalidate_selected_summary()
                    raise Rejected("Selected summary source changed; no provider transfer or export.")
                if command.selected_summary_only:
                    self._selected_summary_pending=(command,observation,self._clock())
            self._actions += 1
            self._observation_reserved=True
            return command.cancel

    def finish_selected_summary(self,command,before,after,text):
        """Retain only an explicit summary of the same fresh reviewed source."""
        with self._lock:
            pending=self._selected_summary_pending
            digest=_text_digest(text)
            if (not self.selected_structural_direct_save or not self._current_locked(command) or
                    not command.selected_summary_only or pending is None or pending[0] is not command or
                    pending[1] is not before or not self._observation_reserved or
                    not self._selected_summary_matches(before) or not self._selected_summary_matches(after) or
                    before.revision==after.revision or after.captured_at<=before.captured_at or after.captured_at<pending[2] or digest is None):
                self.invalidate_selected_summary()
                raise Rejected("Selected source summary not independently retained.")
            self._selected_summary=(secrets.token_hex(24),text,digest,after.captured_at)
            self._selected_summary_pending=None
            if self._sequence is not None:
                self._receipts.append(ControlReceipt("selected_summary","selected",self._actions,True))
                self._last_receipt_command=command
            return True

    def record_selected_transition(self,command,before,receipt):
        """Advance paired retained hashes only from actual verified broker receipt."""
        from .agent_session import AgentReceipt, NextAction, validate_observation, verify_transition
        with self._lock:
            pending=self._selected_step_pending
            if (not self.paired_selected or pending is None or pending[0] is not command or not self._current_locked(command)):
                raise Rejected("No current reserved selected-window transition.")
            _,alias,revision,control_id,kind,role,label=pending
            grant=self._selected_grant(alias)
            try:
                if (grant is None or alias!=self._selected_active or type(receipt) is not AgentReceipt or receipt.verified is not True or
                        receipt.needs_review is not False or type(receipt.action) is not NextAction or receipt.action.kind!=kind or
                        receipt.action.control_id!=control_id or receipt.native_dispatched is not (kind!="wait") or
                        type(receipt.action_count) is not int or receipt.action_count<1 or
                        not self._selected_state_matches(alias,before) or before.revision!=revision):
                    raise Rejected("Reserved transition did not verify.")
                controls=[c for c in before.controls if c.id==control_id]
                if len(controls)!=1 or controls[0].role!=role or controls[0].name!=label:
                    raise Rejected("Reserved structural control changed.")
                after=receipt.observation
                validate_observation(after,grant.identity,self._clock())
                if after.revision==before.revision or not verify_transition(receipt.action,before,after):
                    raise Rejected("Actual selected-app postcondition did not verify.")
                self._selected_states[alias]=(after.state_digest,sha256(after.png).hexdigest())
                self._selected_step_pending=None
                self._receipts.append(ControlReceipt(kind,"selected",self._actions,True))
                self._last_receipt_command=command
                return True
            except Exception:
                self._invalidate_selected_pair()
                raise Rejected("Exact selected-app transition could not be independently retained; re-arm all selected windows.") from None

    def reserve_disambiguation(self, command):
        """One local visible-link clarification, never rank or navigation."""
        with self._lock:
            if (not self._current_locked(command) or not (command.ordinal_only or command.reference_only) or command.read_only or
                    command.search_query is not None or self._observation_reserved or
                    "chrome" not in self.approved_apps or not self._browser_url or
                    not self._identities.get("chrome") or self._pending is not None or
                    self._actions>=self.max_actions):
                raise Rejected("No current local link clarification authority.")
            self._actions+=1
            self._observation_reserved=True
            return command.cancel

    def _sequence_current_locked(self,permit):
        state=self._sequence
        if (type(permit) is not ReviewedSequencePermit or state is None or state["permit"] is not permit or
                not self._live() or permit.cancel.is_set() or (getattr(self,"_authority",None) is not None and not self._authority._lane_live(self)) or
                permit.voice_revision!=self._last_voice or permit.command_revision!=self._last_turn):return False
        try:return state["voice_current"]() is True
        except Exception:return False

    def sequence_current(self,permit):
        with self._lock:
            if self._sequence_current_locked(permit):return True
            if self._sequence is not None and self._sequence["permit"] is permit:self._revoke_locked()
            return False

    def _reviewed_sequence_preflight(self,commands,*,extra_actions=0):
        """Independent immutable-grant and full graph check, no native action."""
        selected=self.selected_structural
        kinds=(selected_sequence_kinds(commands,self.selected_summary_aliases,self.active_selected_alias,allow_compare=self.allow_retained_comparison)
               if selected and self.paired_selected and self.selected_structural_direct_save else sequence_kinds(commands))
        if (kinds is None or not all(_browser_engine_compatible(command,self.browser_engine if not selected else None) for command in commands) or
                (selected and (not self.paired_selected or not self.selected_structural_direct_save)) or
                (not selected and "chrome" not in self.approved_apps) or
                (not selected and any(kind=="open_chrome" and _direct_app_request(command,self.browser_engine)!=("chrome","open") for command,kind in zip(commands,kinds)))):
            raise Rejected("No exact locally reviewed sequence for the current capability is authorized.")
        cost=sum({"open_chrome":1,"search":2,"open_result":1,"back":1,"summarize":1,"save_direct":1,"save_notepad":3,"selected_switch":1,"selected_summary":1,"selected_compare":1,"selected_save":1}[kind] for kind in kinds)
        if self.remaining_actions<cost+extra_actions or (("summarize" in kinds or "selected_summary" in kinds) and not self.allow_provider_frames):
            raise Rejected("Not enough existing actions or frame consent for the whole reviewed sequence.")
        if kinds[-1] in ("save_direct","save_notepad","selected_save"):
            direct=kinds[-1]!="save_notepad"
            leaf=_combined_named_summary(commands[-1]) if selected else _direct_named_summary(commands[-1]) if direct else _named_summary(commands[-1])
            if (leaf is None or self._save_used or self.output_directory is None or
                    direct!=(self.direct_file_save or self.selected_structural_direct_save) or (not direct and "notepad" not in self.approved_apps)):
                raise Rejected("Sequence requires one exact existing locally granted new file destination.")
            destination=ntpath.join(self.output_directory,leaf) if self._root[0]=="windows" else str(PurePosixPath(self.output_directory)/leaf)
            if not _safe_output(destination,self._root) or (self.output_path is not None and not _same_output(destination,self.output_path,self._root)):
                raise Rejected("Reviewed sequence filename does not match its existing folder/file grant.")
        return kinds

    def begin_reviewed_sequence(self,commands,voice_revision,command_revision,*,voice_current):
        """Trusted local review reserves one exact sealed turn, not each step."""
        if getattr(self,"_authority",None) is not None and not self.selected_structural:
            raise Rejected("Unified browser sequence must enter through its shared session authority.")
        return self._begin_reviewed_sequence(commands,voice_revision,command_revision,voice_current=voice_current)

    def _begin_reviewed_sequence(self,commands,voice_revision,command_revision,*,voice_current,route=None):
        with self._lock:
            authority=getattr(self,"_authority",None)
            routed=(type(route) is UnifiedRoutedCommand and authority is not None and authority._admitting_route is route and
                    authority.active_scope is self and route.destination_lane=="browser" and route.sequence_commands is commands and
                    route.voice_revision==voice_revision==self._last_voice and route.command_revision==command_revision==self._last_turn and
                    not route.cancel.is_set())
            if route is not None and not routed:raise Rejected("No exact one-use routed sequence admission.")
            self._revoke_locked()
            if (not self._live() or (not routed and self._commands>=self.max_commands) or type(voice_revision) is not int or
                    (not routed and voice_revision<=self._last_voice) or type(command_revision) is not int or
                    (not routed and command_revision<=self._last_turn) or not callable(voice_current)):
                raise Rejected("No exact locally reviewed sequence for the current capability is authorized.")
            kinds=self._reviewed_sequence_preflight(commands)
            if not routed:
                self._last_voice=voice_revision;self._last_turn=command_revision;self._commands+=1
            try:valid=voice_current() is True
            except Exception:valid=False
            if not valid:raise Rejected("Reviewed sequence sealed voice turn is stale.")
            permit=ReviewedSequencePermit(commands,kinds,voice_revision,command_revision,secrets.token_hex(24),route.cancel if routed else threading.Event())
            self._summary=None  # never borrow a prior task's summary
            if self.selected_structural:self._selected_summaries.clear()
            self._sequence={"permit":permit,"voice_current":voice_current,"index":0,"command":None,
                            "receipt_start":len(self._receipts),"summary":None,"admitting":False,"selected_records":{},"comparison":None}
            return permit

    def sequence_destination(self,permit):
        """Exact already approved local save path (or None), never provider data."""
        with self._lock:
            if not self._sequence_current_locked(permit):return None
            if permit.kinds[-1] not in ("save_direct","save_notepad","selected_save"):return None
            leaf=(_combined_named_summary(permit.commands[-1]) if permit.kinds[-1]=="selected_save" else
                _direct_named_summary(permit.commands[-1]) if permit.kinds[-1]=="save_direct" else _named_summary(permit.commands[-1]))
            if leaf is None or self.output_directory is None:return None
            path=ntpath.join(self.output_directory,leaf) if self._root[0]=="windows" else str(PurePosixPath(self.output_directory)/leaf)
            return path if _safe_output(path,self._root) else None

    def begin_sequence_step(self,permit):
        with self._lock:
            if not self._sequence_current_locked(permit):raise Rejected("Reviewed sequence revoked or stale.")
            state=self._sequence;index=state["index"]
            if state["command"] is not None or self._command is not None or self._pending is not None or index>=len(permit.commands):
                self._revoke_locked();raise Rejected("Sequence step is already consumed or unavailable.")
            kind=permit.kinds[index]
            if kind in ("save_direct","save_notepad") and (state["summary"] is None or self._summary!=state["summary"] or self._summary[0]!=self._browser_url):
                self._revoke_locked();raise Rejected("Sequence file requires its own exact current verified summary.")
            if self.selected_structural and (self._selected_summaries!=state["selected_records"] or
                    (kind in ("selected_compare","selected_save") and (len(state["selected_records"])<2 or self.active_selected_alias not in state["selected_records"]))):
                self._revoke_locked();raise Rejected("Sequence selected-source ledger changed; no later step authorized.")
            state["admitting"]=True
            try:
                command=self._begin_command(permit.commands[index],permit.voice_revision,permit.command_revision,
                    voice_current=state["voice_current"],sequence=permit)
                state["command"]=command;state["receipt_start"]=len(self._receipts)
                return command
            except Exception:
                self._revoke_locked();raise
            finally:state["admitting"]=False

    def finish_sequence_step(self,permit,command,result):
        """Check actual native receipts, not a model result or return code."""
        from .control_runner import ControlResult
        with self._lock:
            state=self._sequence
            if (not self._sequence_current_locked(permit) or state["command"] is not command or not self._current_locked(command) or
                    self._pending is not None or self._last_receipt_command is not command or type(result) is not ControlResult):
                if state is not None and state["permit"] is permit:self._revoke_locked()
                raise Rejected("Sequence step did not produce a current verified native receipt.")
            kind=permit.kinds[state["index"]]
            if self.selected_structural:
                return self._finish_selected_sequence_step(state,command,result,kind)
            receipts=tuple(self._receipts[state["receipt_start"]:]);actual=tuple(r.kind for r in receipts)
            allowed={"open_chrome":(("launch",),("switch",)),"search":(("search",),("launch","search")),
                     "open_result":(("open_link",),),"back":(("back",),),"summarize":(("summarize",),),
                     "save_direct":(("direct_save",),),"save_notepad":(("draft","save"),("launch","draft","save"))}
            expected_app="workspace" if kind=="save_direct" else "notepad" if kind=="save_notepad" else "chrome"
            valid=(actual in allowed[kind] and result.verified_actions==actual and all(r.verified is True and r.app==expected_app for r in receipts) and
                   (result.saved is True and self._saved_verified if kind in ("save_direct","save_notepad") else result.saved is False))
            if kind=="summarize":
                valid=valid and self._summary is not None and self._summary[0]==self._browser_url and self._summary[1]==result.summary and self._summary[2]==_text_digest(result.summary)
            if not valid:
                self._revoke_locked();raise Rejected("Sequence step native effect did not verify; no later step authorized.")
            if kind=="summarize":state["summary"]=self._summary
            elif kind in ("search","open_result","back"):state["summary"]=None
            state["index"]+=1;state["command"]=None
            self._revoke_locked(preserve_sequence=True)
            return state["index"]

    def _finish_selected_sequence_step(self,state,command,result,kind):
        receipts=tuple(self._receipts[state["receipt_start"]:])
        expected={"selected_switch":("switch","selected"),"selected_summary":("selected_summary","selected"),
                  "selected_compare":("selected_compare","selected"),"selected_save":("direct_save","workspace")}[kind]
        valid=(len(receipts)==1 and (receipts[0].kind,receipts[0].app)==expected and receipts[0].verified is True and
            result.verified_actions==((expected[0],) if kind in ("selected_switch","selected_save") else ()) and
            result.saved==(kind=="selected_save"))
        records=state["selected_records"]
        if kind=="selected_switch":
            valid=valid and self.active_selected_alias==command.selected_switch_alias and self._selected_summaries==records
        elif kind=="selected_summary":
            record=self._selected_summary
            valid=valid and self.active_selected_alias not in records and record is not None and record[1]==result.summary and record[2]==_text_digest(result.summary)
            if valid:
                updated={**records,self.active_selected_alias:record}
                valid=self._selected_summaries==updated
                if valid:state["selected_records"]=updated
        elif kind=="selected_compare":
            valid=valid and state["comparison"] is not None and self._selected_summaries==records
        else:
            valid=valid and self._saved_verified and self._selected_summaries==records
        if not valid:
            self._revoke_locked();raise Rejected("Selected sequence step did not independently verify; no later step authorized.")
        state["index"]+=1;state["command"]=None
        self._revoke_locked(preserve_sequence=True)
        return state["index"]

    def finish_reviewed_sequence(self,permit):
        with self._lock:
            state=self._sequence
            if (not self._sequence_current_locked(permit) or state["index"]!=len(permit.commands) or self._command is not None):
                if state is not None and state["permit"] is permit:self._revoke_locked()
                raise Rejected("Reviewed sequence did not verify every step.")
            # A failed/cancelled sequence discards its retained summary. Only
            # a completely verified read-only summary-ending sequence may
            # leave the existing source-bound draft for an explicit later turn.
            self._revoke_locked(retain_sequence_summary=permit.kinds[-1]=="summarize")
            return True

    def begin_command(self, transcript, voice_revision, command_revision, *, voice_current,
                      follow_up=False, followup_offer=None, local_intent=None):
        """Admit a one-shot deliberate final local user turn, never model text.

        voice_current binds the exact trusted local capture revision AND text;
        it is checked on admission, each proposal, claim and completion. A new
        deliberate command immediately invalidates old work before checking it.
        """
        if follow_up is True:
            return self.begin_followup(followup_offer,transcript,voice_revision,command_revision,
                                       voice_current=voice_current,local_intent=local_intent)
        if follow_up is not False or followup_offer is not None or local_intent is not None:
            raise Rejected("Malformed read-only follow-up provenance.")
        return self._begin_command(transcript,voice_revision,command_revision,voice_current=voice_current)

    def _begin_command(self,transcript,voice_revision,command_revision,*,voice_current,route=None,named_alias=None,sequence=None):
        """Private admission shared with exact one-use native route handoff."""
        with self._lock:
            authority=getattr(self,"_authority",None)
            if authority is not None and not authority._lane_live(self):
                raise Rejected("Inactive unified lane cannot consume a command or revoke active work.")
            routed=(type(route) is UnifiedRoutedCommand and authority is not None and
                    authority._admitting_route is route and authority.active_scope is self and
                    self._lane==route.destination_lane and route.transcript==transcript and
                    route.voice_revision==voice_revision==self._last_voice and route.command_revision==command_revision==self._last_turn and
                    self._command is None and self._pending is None and not route.cancel.is_set())
            if route is not None and not routed:
                raise Rejected("No exact one-use sealed routed admission.")
            sequenced=(sequence is not None and route is None and self._sequence_current_locked(sequence) and
                       self._sequence["admitting"] is True and self._sequence["command"] is None and
                       self._sequence["index"]<len(sequence.commands) and transcript==sequence.commands[self._sequence["index"]] and
                       voice_revision==sequence.voice_revision and command_revision==sequence.command_revision and self._command is None)
            if sequence is not None and not sequenced:raise Rejected("No exact one-use reviewed sequence step admission.")
            mapped_alias=route.selected_alias if routed and route.destination_lane=="selected" else named_alias
            if mapped_alias is not None and (authority is None or not self.paired_selected or
                    authority.active_scope is not self or authority._named_alias_for(transcript)!=mapped_alias or
                    mapped_alias==self.active_selected_alias):
                raise Rejected("No exact independently mapped reviewed window alias.")
            if routed:authority._admitting_route=None
            elif not sequenced:self._revoke_locked()
            if self.selected_structural_direct_save and (not isinstance(transcript,str) or
                    (_direct_named_summary(_addressed_text(transcript)) is None and
                     _combined_named_summary(_addressed_text(transcript)) is None and
                     not _compare_retained_request(_addressed_text(transcript)) and
                     _selected_switch_request(_addressed_text(transcript)) is None and mapped_alias is None)):
                self._selected_summary=None
            if (not self._live() or (not (routed or sequenced) and self._commands>=self.max_commands) or self._actions>=self.max_actions or
                    not _plain(transcript,MAX_TRANSCRIPT,multiline=True) or
                    type(voice_revision) is not int or (not (routed or sequenced) and voice_revision<=self._last_voice) or
                    type(command_revision) is not int or (not (routed or sequenced) and command_revision<=self._last_turn) or not callable(voice_current)):
                raise Rejected("No new current sealed control command is authorized.")
            # Consume revisions even when the automatic capability filter
            # refuses a question/negative/ambiguous turn.
            if not (routed or sequenced):
                self._last_voice=voice_revision
                self._last_turn=command_revision
                self._commands+=1
            try:
                valid=voice_current() is True
            except Exception:
                valid=False
            interpreted=_addressed_text(transcript)
            if not _browser_engine_compatible(interpreted,self.browser_engine if "chrome" in self.approved_apps else None):
                raise Rejected("Explicit browser engine differs from or is ambiguous under the selected engine grant; no fallback or launch.")
            compound=_compound_request(interpreted)
            if compound is not None:
                topic,count,leaf,compare=compound
                criteria=_subject_criteria(transcript)
                constraints=_subject_constraints(transcript)
                target_count=_subject_target_count(transcript)
                recommendation_count=_subject_recommendation_count(transcript)
                required=3*count+(1 if self._identities.get("chrome") else 2)+int(compare)
                if (not valid or constraints is None or target_count is None or recommendation_count==-1 or not self.allow_compound_research or (compare and not self.allow_compound_comparison) or
                        (criteria and not self.allow_subject_comparison) or self._save_used or self.remaining_actions<required or
                        self.output_folder is None or not _safe_output(ntpath.join(self.output_folder,leaf) if self._root[0]=="windows" else str(PurePosixPath(self.output_folder)/leaf),self._root)):
                    raise Rejected("Compound public research requires explicit direct-file consent and enough remaining actions for every source and save.")
                command=ControlCommand(self._epoch,voice_revision,command_revision,transcript,self._clock(),secrets.token_hex(24),
                    route.cancel if routed else threading.Event(),output_name=leaf,save_only=True,summary_save=True,direct_file_save=True,
                    compound_research=True,compound_topic=topic,compound_source_count=count,compound_compare=compare,subject_criteria=criteria,subject_constraints=constraints,subject_target_count=target_count,subject_recommendation_count=recommendation_count)
                self._command=command;self._voice_current=voice_current
                self._compound={"command":command,"stage":"search" if self._identities.get("chrome") else "launch",
                    "search_url":"","visited_urls":[],"records":[],"current_title":"","observed_after":self._clock(),"seen_revisions":set(),"subject_evidence":[]}
                # No prior ordinary summary may substitute for a new research source.
                self._summary=None
                return command
            if _compound_like(interpreted):raise Rejected("Malformed or private compound research topic; no ordinary-search fallback.")
            selected_switch_alias=mapped_alias if mapped_alias is not None else _selected_switch_request(interpreted)
            if selected_switch_alias is not None and (not self.paired_selected or self._selected_grant(selected_switch_alias) is None):
                raise Rejected("The exact requested local window is not in an armed reviewed pair.")
            if self.paired_selected and selected_switch_alias is None:
                spoken=_norm(interpreted)
                if (_word(spoken,("pinned window","current window")) or
                        (_word(spoken,("switch","return")) and not _word(spoken,("tab","टैब")))):
                    raise Rejected("Use one exact paired-window alias switch in a separate command; no mixed or guessed target.")
            teaching_only=_teaching_request(interpreted)
            selected_summary_only=self.selected_structural_direct_save and _selected_summary_request(interpreted)
            if selected_summary_only and self.selected_summary_source is None:
                raise Rejected("This exact reviewed window has no explicit summary-export consent.")
            compare_retained_only=_compare_retained_request(interpreted)
            comparison_snapshot=None
            if compare_retained_only:
                if self.allow_retained_comparison:comparison_snapshot=self._create_combined_snapshot()
                if comparison_snapshot is None:
                    raise Rejected("Retained comparison requires separate explicit provider consent and at least two retained selected sources including the exact active source.")
            read_only=teaching_only or selected_summary_only or compare_retained_only or _read_only_request(interpreted)
            back_only=_back_request(interpreted)
            direct_query=_direct_search_query(interpreted)
            correction_query=_correction_query(interpreted)
            verified_correction=(correction_query is not None and self._last_search and bool(self._browser_url))
            if verified_correction:
                direct_query=correction_query
            ordinal_only=(not read_only and direct_query is None and
                          _word(_norm(transcript),("open","kholo","khol","खोलो","खोल","click")) and
                          _word(_norm(transcript),("first","second","third","fourth","fifth","1st","2nd","3rd","4th","5th","1","2","3","4","5","pehla","pehli","dusra","doosra","teesra","पहला","पहली","दूसरा","दूसरी","तीसरा","चौथा","पाँचवाँ")))
            reference_only=(not read_only and direct_query is None and not ordinal_only and _reference_request(interpreted))
            candidate=_search_candidate(interpreted)
            direct_app,direct_app_mode=(None,None) if mapped_alias is not None else _direct_app_request(interpreted,self.browser_engine)
            if direct_app is not None and (direct_app not in self.approved_apps or
                    (direct_app_mode=="switch" and not self._identities.get(direct_app)) or
                    (direct_app=="notepad" and self.output_folder is not None and
                     (not self._saved_verified or not self._identities.get("notepad")))):
                raise Rejected("The exact requested app is not available in this locally authorized mode.")
            requested_rank=(_rank_request(interpreted) if ordinal_only and
                            _verified_search_source(self._browser_url,self.approved_hosts) else None)
            output_name=None;save_only=False;summary_save=False;direct_save=False;combined_snapshot=None
            if direct_query is None and _save_word(interpreted):
                save_only=True
                direct_name=_direct_named_summary(interpreted)
                combined_name=_combined_named_summary(interpreted)
                if combined_name is not None:
                    combined_snapshot=self._create_combined_snapshot()
                    if combined_snapshot is None:
                        raise Rejected("Combined export requires at least two separately consented retained selected-window summaries, including the exact active source; no truncation or inactive recapture.")
                    direct_name=combined_name
                if self.direct_file_save or self.selected_structural_direct_save:
                    if direct_name is None or self.summary_text is None or self.output_folder is None or self._save_used:
                        raise Rejected("Direct-file mode requires a current retained summary and an exact 'save summary directly as <filename>.txt' instruction.")
                    direct_save=True;output_name=direct_name
                else:
                    if direct_name is not None:
                        raise Rejected("Direct-file save is a separate explicitly authorized mode; no Notepad fallback.")
                    output_name=_named_summary(interpreted)
                if output_name is not None:
                    summary_save=True
                    if (self.summary_text is None or (not direct_save and "notepad" not in self.approved_apps) or
                            self.output_directory is None or self._save_used):
                        raise Rejected("Named output requires an actual retained summary and a current explicit local output grant.")
                    named=(ntpath.join(self.output_directory,output_name) if self._root[0]=="windows"
                           else str(PurePosixPath(self.output_directory)/output_name))
                    if (not _safe_output(named,self._root) or
                            (self.output_path is not None and not _same_output(named,self.output_path,self._root))):
                        raise Rejected("Spoken filename does not match the exact preselected file. Choose the intended new file locally first.")
                else:
                    fixed=_fixed_save_intent(interpreted)
                    if fixed is None or self.output_path is None or "notepad" not in self.approved_apps:
                        raise Rejected("Use one complete explicit summary-save instruction and the exact preselected local destination.")
                    summary_save,location=fixed
                    if location is not None and (self.output_directory is None or
                            ntpath.basename(self.output_directory).casefold()!=location):
                        raise Rejected("Spoken output location does not match the exact locally selected file or folder.")
                    if summary_save and self._summary is None:
                        raise Rejected("No actual retained source-bound summary is available to save.")
                    if not summary_save and self._summary is not None:
                        raise Rejected("Use an explicit source-bound summary-save instruction for this current document.")
            mixed_back=any(interpreted[m.end():].strip() and _back_request(interpreted[:m.start()]) for m in
                           re.finditer(r"\s+(?:and(?:\s+then)?|then|aur|और|phir|फिर)\s+|[;,.!?]",interpreted,re.I))
            if (not valid or _private_text(transcript) or _mixed_read_only(interpreted) or _mixed_reference(interpreted) or mixed_back or (read_only and not self.allow_provider_frames) or
                    (self.selected_structural_direct_save and not (read_only or direct_save or selected_switch_alias is not None)) or
                    (back_only and ("chrome" not in self.approved_apps or self._previous_browser_url in ("","about:blank",self._browser_url))) or
                    (not read_only and not back_only and not reference_only and direct_app is None and selected_switch_alias is None and not verified_correction and not _imperative(interpreted)) or
                    (not read_only and _indirect(interpreted)) or
                    (not read_only and "?" in transcript) or
                    (correction_query is not None and direct_query!=correction_query) or
                    (candidate is not None and not _public_query(candidate[0])) or
                    (not read_only and not back_only and not reference_only and direct_app is None and selected_switch_alias is None and direct_query is None and not _positive(interpreted))):
                raise Rejected("Command is not an exact deliberate authorized ordinary task.")
            command=ControlCommand(self._epoch,voice_revision,command_revision,transcript,
                self._clock(),secrets.token_hex(24),route.cancel if routed else threading.Event(),direct_query,read_only,ordinal_only,reference_only,teaching_only,back_only,
                output_name=output_name,requested_rank=requested_rank,direct_app=direct_app,direct_app_mode=direct_app_mode,
                save_only=save_only,summary_save=summary_save,direct_file_save=direct_save,
                selected_switch_alias=selected_switch_alias,selected_summary_only=selected_summary_only,
                combined_summary_save=combined_snapshot is not None,compare_retained_only=compare_retained_only)
            self._command=command
            self._voice_current=voice_current
            if combined_snapshot is not None:
                self._combined_snapshot=combined_snapshot;self._combined_command=command
            if comparison_snapshot is not None:
                self._comparison_snapshot=comparison_snapshot;self._comparison_command=command
            return command

    @staticmethod
    def _search_intent(heard, correction):
        return (_word(heard,("search","find","google","सर्च","खोज","ढूंढ","dhundo","dhundho")) or
                (correction and _word(heard,("instead","actually","change","chahiye","चाहिए"))))

    @staticmethod
    def _ordinal_matches(heard,ordinal):
        aliases={1:("first","1st","1","pehla","pehli","पहला","पहली"),
                 2:("second","2nd","2","dusra","doosra","दूसरा","दूसरी"),
                 3:("third","3rd","3","teesra","तीसरा"),
                 4:("fourth","4th","4","चौथा"),5:("fifth","5th","5","पाँचवाँ")}
        matched={i for i,words in aliases.items() if _word(heard,words)}
        return matched=={ordinal}

    def authorize(self, command, kind, app, *, value="", url="", title="", ordinal=0,
                  evidence=None, target_verified=False, workspace_identity=None):
        """Validate one typed proposal against the exact live command and grant.

        target_verified is a fresh local native check, NOT a planner field.
        Existing native broker must separately enforce all pre/postconditions.
        """
        with self._lock:
            if not self._current_locked(command):
                if self._command is command:self._revoke_locked()
                raise Rejected("Control command is stale or cancelled.")
            workspace_request=((self.direct_file_save or self.selected_structural_direct_save) and command.direct_file_save and kind=="direct_save" and app=="workspace" and
                               workspace_identity==self._workspace_identity and type(workspace_identity) is str)
            if (self._pending is not None or self._actions>=self.max_actions or type(kind) is not str or kind not in KINDS or
                    type(app) is not str or (app not in self.approved_apps and not workspace_request) or type(target_verified) is not bool or
                    (workspace_identity is not None and not workspace_request) or
                    not _plain(value,MAX_TEXT,empty=True,multiline=True) or not _plain(url,4096,empty=True) or
                    not _plain(title,500,empty=True) or type(ordinal) is not int or not 0<=ordinal<=20):
                raise Rejected("Invalid or exhausted scoped operation.")
            if command.compound_research:
                return self._authorize_compound(command,kind,app,value,url,title,ordinal,evidence,target_verified,workspace_request)
            heard=_norm(command.transcript)
            if command.selected_switch_alias is not None:
                raise Rejected("Exact paired-window switch requires its dedicated locally verified permit.")
            if command.direct_app is not None:
                required="switch" if self._identities.get(command.direct_app) else "launch"
                if (self._last_receipt_command is command or app!=command.direct_app or kind!=required or
                        (required=="launch" and command.direct_app_mode!="open")):
                    raise Rejected("Direct app command authorizes only exact approved launch or focus.")
            if command.direct_file_save and not workspace_request:
                raise Rejected("Exact direct-file command grants only the pinned workspace output, no other action.")
            if not command.direct_file_save and kind=="direct_save":
                raise Rejected("No explicit direct-file summary command authority.")
            if not command.direct_file_save and command.output_name is not None and (app!="notepad" or kind not in {"launch","draft","save"}):
                raise Rejected("Named summary output grants only the exact local Notepad save workflow.")
            if not command.direct_file_save and command.save_only and (app!="notepad" or kind not in {"launch","draft","save"}):
                raise Rejected("Exact save command grants only the approved local Notepad document workflow.")
            if (self.output_folder is not None and app=="notepad" and command.output_name is None and
                    not (command.direct_app=="notepad" and kind=="switch" and self._saved_verified and self._identities.get("notepad"))):
                raise Rejected("Selected output directory permits only one explicitly named summary save, not arbitrary editing.")
            if command.back_only and (command.follow_up or app!="chrome" or kind!="back"):
                raise Rejected("Addressed return only grants the exact previous public page operation.")
            if command.reference_only or (command.ordinal_only and
                    (kind!="open_link" or app!="chrome" or command.requested_rank is None or type(evidence) is not OrganicRankEvidence)):
                raise Rejected("Ambiguous visible result request needs local title clarification; exact target is not verified.")
            if command.read_only and (app!="chrome" or kind!="summarize"):
                raise Rejected("Read-only explanation grants no native action authority.")
            if command.search_query is not None and (app!="chrome" or kind not in {"launch","search"}):
                raise Rejected("This deliberate turn authorizes only the exact public search, not interpreting its query as another command.")
            if (command.search_query is not None and self._last_receipt_command is command and self._receipts and
                    self._receipts[-1].kind=="search"):
                raise Rejected("Exact deliberate search has already completed; a new command is required.")
            current=self._workspace_identity if workspace_request else self._identities.get(app, "")
            # Every current-window action uses the actual local target identity;
            # launch is separately verified afterward as an exact fresh blank.
            if kind!="launch" and (not target_verified or not current):
                raise Rejected("Exact locally verified application target required.")
            ok=False
            expected_source=""
            observed_revision=""
            if kind=="launch":
                if not value and not url and not title and ordinal==0 and evidence is None and not current:
                    appwords=_browser_app_words(self.browser_engine) if app=="chrome" else ("notepad","note pad","नोटपैड","नोट पैड")
                    explicit=_word(heard,appwords) and _word(heard,("open","launch","start","kholo","khol","खोलो","खोल"))
                    implied=(app=="chrome" and self._search_intent(heard,self._last_search) or
                             app=="notepad" and (_word(heard,appwords) or self._summary is not None and self.output_directory is not None) and _word(heard,("write","type","save","likho","likh","लिखो","लिख","सेव")))
                    ok=explicit or implied
            elif kind=="search":
                ok=(app=="chrome" and self.allow_provider_frames and _public_query(value) and
                    (value==command.search_query if command.search_query is not None else
                     _contains_literal(heard,value) and self._search_intent(heard,self._last_search)) and
                    not url and not title and ordinal==0 and evidence is None)
            elif kind=="open_link":
                expected_source=self._browser_url
                common=(app=="chrome" and self.allow_provider_frames and not value and bool(expected_source) and
                        _public_url(url,self.approved_hosts,result=True) and url!=expected_source and
                        type(evidence) in (VisibleLink,OrganicRankEvidence) and evidence.identity_key==current and
                        _plain(evidence.revision,128) and evidence.source_url==expected_source and
                        type(evidence.captured_at) in (int,float) and math.isfinite(evidence.captured_at) and
                        0<=self._clock()-evidence.captured_at<=MAX_OBSERVATION_AGE)
                if command.ordinal_only:
                    ranked=(common and not self._observation_reserved and type(evidence) is OrganicRankEvidence and _organic_groups(evidence) and
                            _verified_search_source(expected_source,self.approved_hosts) and type(command.requested_rank) is int and
                            ordinal==command.requested_rank and 1<=ordinal<=len(evidence.groups))
                    selected=evidence.groups[ordinal-1] if ranked else None
                    ok=bool(ranked and selected.title==title and selected.url==url)
                else:
                    ok=(common and type(evidence) is VisibleLink and type(evidence.ordinal) is int and
                        ordinal==evidence.ordinal and ordinal>0 and type(evidence.result_rank_verified) is bool and
                        title==evidence.title and bool(title.strip()) and url==evidence.url and
                        _word(heard,("open","kholo","khol","खोलो","खोल","click")) and _contains_literal(heard,title))
                if ok:observed_revision=evidence.revision
            elif kind=="back":
                expected_source=self._browser_url
                destination=self.back_destination(command)
                ok=(command.back_only and not command.follow_up and app=="chrome" and bool(destination) and url==destination and
                    not value and not title and ordinal==0 and type(evidence) is BackEvidence and
                    evidence.identity_key==current and evidence.source_url==expected_source and
                    _plain(evidence.revision,128) and type(evidence.captured_at) in (int,float) and
                    math.isfinite(evidence.captured_at) and 0<=self._clock()-evidence.captured_at<=MAX_OBSERVATION_AGE)
                if ok:observed_revision=evidence.revision
            elif kind=="summarize":
                expected_source=self._browser_url
                ok=(app=="chrome" and self.allow_provider_frames and bool(expected_source) and not value and
                    not url and not title and ordinal==0 and evidence is None and
                    (not command.read_only or not self._observation_reserved) and
                    (command.read_only or _word(heard,("summarize","summary","explain","samjhao","सारांश","समझाओ","important information"))))
            elif kind=="draft":
                summary=self._summary
                summary_match=(summary is not None and value==summary[1] and _text_digest(value)==summary[2]
                    and (command.summary_save or (not command.save_only and _word(heard,("summary","summarize","सारांश","iska","इसका")))))
                # The native body is an exact user-supplied substring; do
                # not infer or transform untrusted model-generated literal text.
                literal_match=(not command.summary_save and command.output_name is None and self.output_folder is None and bool(value) and
                               re.search(r"(?<!\w)"+re.escape(value)+r"(?!\w)",command.transcript) is not None)
                ok=(app=="notepad" and _text_digest(value) is not None and (summary_match or literal_match) and
                    (_word(heard,("write","type","draft","likh","likho","लिख","लिखो","टाइप")) or
                     summary_match and _word(heard,("save","सेव","सहेज","सहेजो"))) and
                    not url and not title and ordinal==0 and evidence is None and self._draft is None)
            elif kind=="save":
                # `value` is exact local verified draft body, `url` is exact
                # new local path (legacy generic typed string field); no remote.
                ok=(app=="notepad" and not self._save_used and self._draft is not None and
                    value==self._draft[1] and _text_digest(value)==self._draft[2] and _same_output(url,self.save_command_path(command),self._root) and
                    _word(heard,("save","सेव","सहेज","सहेजो")) and not title and ordinal==0 and evidence is None)
            elif kind=="direct_save":
                selected=self.selected_structural_direct_save
                summary=self._direct_save_summary(command)
                expected_source=(summary[0] if summary is not None else "") if selected else self._browser_url
                source_ok=(type(evidence) is SelectedSummarySaveEvidence and self._selected_summary_matches(evidence.observation) and
                           summary is not None and evidence.observation.captured_at>=max(command.issued_at,summary[3])) if selected else evidence is None
                if selected and not source_ok:
                    self.invalidate_selected_summary()
                    raise Rejected("Selected source changed or is not independently verified; no export.")
                if selected:observed_revision=evidence.observation.revision
                ok=(workspace_request and command.save_only and command.summary_save and not self._save_used and
                    summary is not None and summary[0]==expected_source and expected_source not in ("","about:blank") and
                    value==summary[1] and _text_digest(value)==summary[2] and bool(validate_text(value)) and
                    _same_output(url,self.save_command_path(command),self._root) and not title and ordinal==0 and source_ok)
            elif kind=="structural":
                # No unrestricted clicks, shortcuts or model text. Existing
                # broker remains responsible for exact control/foreground and
                # structural effect review. Chrome navigation must use links.
                ok=(value in STRUCTURAL and value in selected_structural_kinds(command) and not url and not title and ordinal==0 and evidence is None)
            elif kind=="switch":
                appwords=_browser_app_words(self.browser_engine) if app=="chrome" else ("notepad","note pad","नोटपैड","नोट पैड")
                ok=(not value and not url and not title and ordinal==0 and evidence is None and
                    (command.direct_app==app or (_word(heard,appwords) and
                    _word(heard,("switch","open","show","kholo","खोलो","write","save","likh","लिख")))))
            if not ok:
                raise Rejected("Operation not independently within the current ordinary control scope; review separately.")
            permit=ActionPermit(command.epoch,self._actions+1,kind,app,value,url,title,ordinal,
                observed_revision,current,expected_source,secrets.token_hex(24),command.cancel)
            self._pending=permit
            self._claimed=False
            return permit

    def claim(self, permit):
        """Consume exactly one local permit before native dispatch; no replay."""
        with self._lock:
            if (type(permit) is not ActionPermit or self._pending is not permit or self._claimed or
                    not self._current_locked(self._command) or self._actions>=self.max_actions):
                raise Rejected("Invalid, stale or already consumed action permit.")
            if self._command.combined_summary_save and not self._combined_permit_current(permit):
                self.invalidate_selected_summary()
                raise Rejected("Combined retained source snapshot changed; no file creation.")
            if self._command.compound_research and not self._compound_permit_current(permit):
                self._revoke_locked();raise Rejected("Exact compound research stage changed; no dispatch.")
            self._claimed=True
            if self.selected_structural_direct_save and permit.kind=="direct_save":self._selected_save_started=self._clock()
            self._actions+=1
            if permit.kind=="summarize" and self._command.read_only:self._observation_reserved=True
            if permit.kind in {"save","direct_save"}:self._save_used=True # no retry after uncertain creation
            return permit.cancel

    def permit_current(self, permit):
        """Call in the existing broker guard immediately before every input.

        A permit expires/revokes when the local final capture revision changes;
        native adapter must not merely cache the initial claim result.
        """
        with self._lock:
            valid=(type(permit) is ActionPermit and self._pending is permit and self._claimed and self._current_locked(self._command))
            if valid and self._command.combined_summary_save:valid=self._combined_permit_current(permit)
            if valid and self._command.compound_research:valid=self._compound_permit_current(permit)
            if not valid and self._pending is permit:
                self._revoke_locked()
            return valid

    def _combined_permit_current(self,permit):
        snapshot=self._current_combined_snapshot(self._command)
        return bool(snapshot is not None and permit.kind=="direct_save" and
                    permit.expected_source==snapshot.token and permit.value==snapshot.text and _text_digest(permit.value)==snapshot.digest)

    def _compound_permit_current(self,permit):
        state=self._compound_current(self._command)
        return bool(state is not None and state["stage"]==permit.kind and
                    (permit.kind!="direct_save" or (permit.expected_source==self._browser_url and
                     permit.value==self.compound_output_text(self._command))))

    def selected_summary_save_current(self,permit,observation):
        """Independent source equality check on typed fresh native observation."""
        with self._lock:
            summary=self._direct_save_summary(self._command) if type(self._command) is ControlCommand else None
            valid=(self.selected_structural_direct_save and self.permit_current(permit) and
                   permit.kind=="direct_save" and summary is not None and
                   summary[0]==permit.expected_source and self._selected_summary_matches(observation) and
                   self._selected_save_started is not None and observation.captured_at>self._selected_save_started and
                   observation.revision!=permit.observed_revision)
            if not valid:self.invalidate_selected_summary()
            return valid

    def finish(self, permit, evidence):
        """Accept only local independently verified effect, at most once.

        Failure/revocation after possible native dispatch is uncertain: stop
        current task; never retry, clean up or invent a success receipt.
        """
        with self._lock:
            if (type(permit) is not ActionPermit or self._pending is not permit or not self._claimed or
                    not self._current_locked(self._command)):
                if self._pending is permit:self._revoke_locked()
                raise Rejected("Action completion is stale or unverified.")
            if permit.kind=="direct_save":
                command=self._command
                result=evidence.result if type(evidence) is DirectSaveEvidence else None
                raw=validate_text(permit.value)
                exact=(ntpath.join(self.output_folder,command.output_name) if self._root[0]=="windows"
                       else str(PurePosixPath(self.output_folder)/command.output_name))
                selected=self.selected_structural_direct_save
                summary=self._direct_save_summary(command)
                source_ok=(type(evidence) is DirectSaveEvidence and self._selected_summary_matches(evidence.source_observation) and
                           evidence.source_observation.revision!=permit.observed_revision and self._selected_save_started is not None and
                           evidence.source_observation.captured_at>self._selected_save_started) if selected else (
                    type(evidence) is DirectSaveEvidence and evidence.source_observation is None and permit.expected_source==self._browser_url)
                valid=((self.direct_file_save or selected) and command.direct_file_save and permit.app=="workspace" and self._save_used and
                       type(evidence) is DirectSaveEvidence and evidence.identity_key==permit.expected_identity==self._workspace_identity and
                       summary is not None and summary[0]==permit.expected_source and source_ok and
                       summary[1]==permit.value and _same_output(permit.url,exact,self._root) and
                       type(result) is WorkspaceEvidence and type(result.parts) is tuple and result.parts==(command.output_name,) and
                       type(result.kind) is str and result.kind=="text" and type(result.size) is int and result.size==len(raw) and
                       type(result.sha256) is str and result.sha256==sha256(raw).hexdigest())
            else:
                valid=(type(evidence) is ActionEvidence and evidence.kind==permit.kind and evidence.app==permit.app and
                    evidence.verified is True and _plain(evidence.identity_key,256) and
                    evidence.browser_engine==(self.browser_engine if permit.app=="chrome" else "") and
                    (not permit.expected_identity or evidence.identity_key==permit.expected_identity))
            if valid:
                kind=permit.kind
                if kind=="launch":
                    valid=(evidence.blank is True and (evidence.url=="about:blank" if permit.app=="chrome" else evidence.text==""))
                    if valid:
                        self._identities[permit.app]=evidence.identity_key
                        if permit.app=="chrome":self._browser_url="about:blank"
                elif kind=="search":
                    valid=evidence.query==permit.value and _search_url(evidence.url,permit.value,self.approved_hosts)
                    if valid:
                        if self._browser_url not in ("","about:blank",evidence.url):self._previous_browser_url=self._browser_url
                        self._browser_url=evidence.url
                        self._last_search=True
                        self._summary=None
                elif kind=="open_link":
                    valid=(evidence.source_url==permit.expected_source and evidence.url==permit.url and
                           _public_url(evidence.url,self.approved_hosts,result=True))
                    if valid:
                        if self._browser_url not in ("","about:blank",evidence.url):self._previous_browser_url=self._browser_url
                        self._browser_url=evidence.url
                        self._summary=None
                elif kind=="back":
                    valid=((self._command.back_only or self._command.compound_research) and not self._command.follow_up and
                           evidence.source_url==permit.expected_source==self._browser_url and
                           evidence.url==permit.url==self._previous_browser_url and
                           evidence.url not in ("","about:blank",evidence.source_url) and
                           not any((evidence.query,evidence.text,evidence.sha256,evidence.path)))
                    if valid:
                        self._previous_browser_url,self._browser_url=self._browser_url,evidence.url
                        self._summary=None
                elif kind=="summarize":
                    digest=_text_digest(evidence.text)
                    valid=(evidence.source_url==permit.expected_source and digest is not None and evidence.sha256==digest)
                    if self._command.compound_research:
                        valid=(valid and len(evidence.text)<=2000 and not any((evidence.query,evidence.url,evidence.path)) and
                               evidence.blank is False)
                    if valid and not self._command.compound_research:
                        if _word(_norm(self._command.transcript),("summarize","summary","सारांश")):
                            self._summary=(evidence.source_url,evidence.text,digest)
                        else:
                            self._summary=None
                elif kind=="draft":
                    digest=_text_digest(permit.value)
                    valid=(digest is not None and _text_digest(evidence.text)==digest and evidence.sha256==digest and not evidence.path)
                    if valid:self._draft=(evidence.identity_key,evidence.text,digest)
                elif kind=="save":
                    digest=_text_digest(permit.value)
                    candidate_hashes={digest,sha256(permit.value.replace("\r\n","\n").replace("\r","\n").replace("\n","\r\n").encode("utf-8")).hexdigest()}
                    valid=(digest is not None and _text_digest(evidence.text)==digest and evidence.sha256 in candidate_hashes and
                           _same_output(evidence.path,permit.url,self._root))
                    if valid:self._saved_verified=True
                elif kind=="direct_save":
                    self._saved_verified=True
                elif kind in {"structural","switch"}:
                    # Native broker supplies actual verified semantic effect.
                    valid=not any((evidence.query,evidence.text,evidence.path,evidence.sha256))
            if not valid:
                self._revoke_locked()
                raise Rejected("Native effect not independently verified. Stop; no automatic repeat.")
            if self._command.compound_research:
                state=self._compound_current(self._command)
                if state is None or state["stage"]!=permit.kind:
                    self._revoke_locked();raise Rejected("Compound research receipt no longer matches exact current stage.")
                if permit.kind=="launch":state["stage"]="search"
                elif permit.kind=="search":state["search_url"]=evidence.url;state["stage"]="open_link"
                elif permit.kind=="open_link":
                    state["visited_urls"].append(evidence.url);state["current_title"]=permit.title;state["stage"]="summarize"
                elif permit.kind=="summarize":
                    state["records"].append((evidence.source_url,state["current_title"],evidence.text,evidence.sha256))
                    state["stage"]=("compare" if self._command.compound_compare else "direct_save") if len(state["records"])==self._command.compound_source_count else "back"
                elif permit.kind=="back":state["stage"]="open_link"
                elif permit.kind=="direct_save":state["stage"]="complete"
                state["observed_after"]=self._clock()
            receipt=ControlReceipt(permit.kind,permit.app,permit.sequence,True)
            self._receipts.append(receipt)
            self._last_receipt_command=self._command
            self._pending=None
            self._claimed=False
            self._selected_save_started=None
            return receipt

    def fail(self, permit):
        with self._lock:
            if self._pending is permit:
                self._revoke_locked()

"""Bounded requested-candidate cardinality, separate from visited URLs.

This is a conservative lexical check on a semantic model proposal, not an
intent planner. Numerals in price, duration, source budgets, and selected
window references are not subject counts. Unknown/ambiguous quantities do
not mint a target or a larger browsing budget.
"""
from dataclasses import dataclass
import re
import unicodedata

_NUMBERS={"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"ten":10,
          "ek":1,"do":2,"teen":3,"char":4,"chaar":4,"paanch":5,"panch":5,"chhe":6,
          "एक":1,"दो":2,"तीन":3,"चार":4,"पाँच":5,"पांच":5,"छह":6,"सात":7,"आठ":8,"नौ":9,"दस":10,
          "both":2}
_NUM=r"(?:\d+|"+ "|".join(sorted(map(re.escape,_NUMBERS),key=len,reverse=True))+r")"
_LB=r"(?<![\w\u0900-\u0903\u093a-\u094f\u0951-\u0957\u0962-\u0963])";_RB=r"(?![\w\u0900-\u0903\u093a-\u094f\u0951-\u0957\u0962-\u0963])"
def token(expression):return _LB+r"(?:"+expression+r")"+_RB

_ACTION=re.compile(token(r"find|list|identify|compare|recommend|suggest|select|choose|pick|research|search|show|give|need|want|look for|collect|fetch|dhundo|dhoondo|dhundho|batao|chahiye|chuno|dikhao|ढूंढो|ढूँढो|खोजो|बताओ|चाहिए|चुनो|दिखाओ|तुलना"))
_NON_SUBJECT=re.compile(r"^(?:(?:public|approved|reviewed|pinned|selected|open|different|distinct|independent|independently verified|स्वीकृत|समीक्षित)\s+){0,3}(?:sources?|pages?|urls?|websites?|sites?|links?|windows?|screens?|files?|documents?|reports?|results?|articles?|reading sources?|resources?|स्रोत|पेज|वेबसाइट(?:ों)?|साइट(?:ों)?|लिंक|विंडो|ऐप विंडो|फ़ाइल|फाइल|दस्तावेज़|रिपोर्ट)"+_RB)
_UNITS=re.compile(r"^(?:hours?|hrs?|minutes?|mins?|seconds?|secs?|days?|weeks?|months?|years?|rupees?|rs\.?|inr|usd|dollars?|euros?|pounds?|gb|mb|kb|tb|watts?|volts?|amps?|kg|grams?|g|cm|mm|m|km|metres?|meters?|litres?|liters?|percent|percentage|अंक|घंटे?|मिनट|दिन|सप्ताह|महीने?|साल|रुपये|रुपए|वर्ष|किलो|प्रतिशत)"+_RB)
_CONSTRAINT_BEFORE=re.compile(r"(?:under|below|less than|more than|over|up to|at most|maximum|min(?:imum)?|within|budget(?: of)?|price(?: of)?|duration(?: of)?|around|approximately|से कम|से ज्यादा|तक|बजट|कीमत)\s*$")
_COUNT_WORD=re.compile(_LB+_NUM+_RB+r"\s+(?=\S)")
_CORRECTION=re.compile(r"^(?:(?:actually|instead|make it|change (?:it|that) to|now|ab|nahi|actually make it|अब|नहीं|बदलकर)\s*[, :]+)"+_NUM+r"(?:\s+(?:instead|only|hi|ही))?[.!।]?$")
_SELECTED=re.compile(token(r"reviewed|approved|pinned|selected|स्वीकृत|समीक्षित")+r"\s+(?:apps?|windows?|ऐप|विंडो)"+_RB)

def _number(value):
    return int(value) if value.isdecimal() else _NUMBERS.get(value)


# Role classification is deliberately local and conservative: the count
# adjacent to a selection act cannot replace the earlier discovery target.
_DISCOVERY = re.compile(token(r"find|list|identify|compare|research|search|show|give|need|want|look for|collect|fetch|dhundo|dhoondo|dhundho|dikhao|ढूंढो|ढूँढो|खोजो|चाहिए|दिखाओ|तुलना"))
_SELECTION = re.compile(token(r"recommend|suggest|select|choose|pick|shortlist|nominate|narrow down|recommendation|winner|chuno|batao|चुनो|सुझाओ|बताओ"))
_WINNER = re.compile(r"^(?:(?:best|top|final|preferred|eligible|winning|most suitable|सबसे अच्छा|सबसे अच्छे)\s+)?(?:winners?|recommendations?|recommendation slots?|choices?|picks?|selections?|विजेता|सिफारिश(?:ें)?|चयन)"+_RB)
_SELECT_PREFIX = re.compile(token(r"recommend|suggest|select|choose|pick|shortlist|nominate|narrow down|chuno|batao|चुनो|सुझाओ|बताओ")+r"(?:\s+(?:me|us|for me|the|a|your|our|best|top|final|preferred|most suitable|at most|at least|up to|exactly|no more than|sirf|bas|only|ekdam|sabse achha|सबसे अच्छा|एकदम|केवल|सिर्फ))*\s*$")
_TOP_SELECTION = re.compile(token(r"top|best|shortlisted")+r"\s*$")
_POST_SELECT = re.compile(r"^(?:(?:best|top|final|preferred|sabse accha|sabse achha|सबसे अच्छा)\s+)?"+token(r"recommend|suggest|choose|pick|select|chuno|batao|चुनो|सुझाओ|बताओ"))
_WINNER_PRONOUN = re.compile(r"^(?:for me|from (?:them|these|those|the candidates)|among them|of (?:them|these|those)|as (?:the |a )?winner|winner|please|[,.!?।]|$|(?:mere liye|inme se|unme se|मेरे लिए|इनमें से)"+_RB+r")")
_ORDINAL_SELECT = re.compile(token(r"recommend|suggest|select|choose|pick|shortlist|chuno|चुनो")+r"\s+(?:(?:the|a|me|us|only|just)\s+)*(?:"+token(r"first|second|third|fourth|fifth|last|1st|2nd|3rd|4th|5th|pehla|pehle|dusra|doosra|पहला|पहले|दूसरा|दूसरे")+r")")
_NEGATIVE_NOUN_SELECT = re.compile(token(r"(?:skip|omit|avoid|exclude)\s+(?:(?:the|any|all)\s+)?(?:recommendations?|selection|shortlist|winners?)|(?:do not|don't|dont|never|not)\s+(?:need|want|require|include|make)\s+(?:(?:a|any|the|one)\s+)?(?:recommendations?|selection|shortlist|winners?)|(?:recommendations?|selection|shortlist|winners?)\s+(?:(?:is|are)\s+)?(?:not required|not needed|unnecessary|not wanted)|(?:no|without)\s+(?:recommendations?|winners?|selections?|shortlist)|(?:choose|pick|select|recommend|suggest)\s+(?:none|nothing)|(?:koi|कोई)\s+(?:recommendation|सिफारिश)\s+(?:nahi|nahin|नहीं)"))
_RANK = re.compile(token(r"rank(?:ing)?|order by|sort by|ranked list|ranking|रैंक|क्रमबद्ध"))
_NEG_SELECT = re.compile(token(r"(?:do not|don't|dont|never|not)\s+(?:recommend|suggest|choose|pick|select)|(?:recommend|suggest|choose|pick|select|chuno|batao)\s+(?:mat|nahi|nahin)|(?:mat|nahi|nahin)\s+(?:recommend|suggest|choose|pick|select|chuno)|(?:सुझाओ|चुनो|सिफारिश)\s*(?:मत|नहीं)|(?:मत|नहीं)\s*(?:सुझाओ|चुनो|सिफारिश)"))
_REQUEST = re.compile(token(r"mujhe|mere liye|hame|hume|मुझे|मेरे लिए|हमें"))
_TOPIC_BEFORE = re.compile(token(r"ke|ki|ka|के|की|का")+r"\s*$")
_POST_DISCOVERY = re.compile(token(r"dhundo|dhoondo|dhundho|doondho|dikhao|chahiye|ढूंढो|ढूँढो|खोजो|दिखाओ|चाहिए"))
_INTRODUCER = re.compile(token(r"find|list|identify|compare|recommend|suggest|select|choose|pick|research|search(?: for)?|show|give|need|want|look for|collect|fetch|of|me|for me|at least|exactly|only|just|top|best|sirf|bas|mere liye|mujhe|doondh|dhundo|dhundho|dhund|हमें|मुझे|मेरे लिए|केवल|सिर्फ|बस|ढूंढो|ढूँढो|खोजो|बताओ|चाहिए|चुनो|दिखाओ|bro|yar|yaar|cloudy")+r"\s*(?:[, :]\s*)?$")

@dataclass(frozen=True)
class CountIntent:
    candidates: frozenset[int] = frozenset()
    recommendations: frozenset[int] = frozenset()
    ranking: bool = False

def count_intent(text, *, prior=0, followup=False):
    """Extract roles from explicit quantities; never use a winner as a visit or candidate budget.

    A separate discovery after another discovery remains ambiguous. A subsequent
    selection uses earlier candidates (or the retained local draft), including
    pronominal selections such as "one for me". Unsupported rank/multi-winner
    objectives remain distinguishable for clarification rather than flattening.
    """
    if type(text) is not str:return CountIntent()
    heard=" ".join(unicodedata.normalize("NFKC",text).casefold().replace("’","'").split())
    ranked=bool(_RANK.search(heard))
    correction=re.split(r"\s+(?:and (?:retain|keep|preserve) (?:the )?(?:same|previous|other|existing) (?:criteria|constraints|requirements)|aur (?:baaki|baki) (?:same|waise hi) rakh(?:o|na)|और बाकी वही रखो)(?:[.!।])?$",heard,maxsplit=1)[0]
    if (prior or followup) and _CORRECTION.fullmatch(correction):
        values=[_number(m[0]) for m in re.finditer(_LB+_NUM+_RB,correction)]
        return CountIntent(frozenset(v for v in values if v is not None),ranking=ranked)
    if not (_ACTION.search(heard) or _SELECTION.search(heard) or _NEG_SELECT.search(heard) or _NEGATIVE_NOUN_SELECT.search(heard) or re.search(token(r"recommendations?|winners?|selections?|shortlist"),heard)) and not ((prior or followup) and re.match(r"(?:(?:only|sirf|bas|just|केवल|सिर्फ|बस)\s+)?"+_NUM+r"\s+",heard)):
        return CountIntent(ranking=ranked)
    counts=set(); selections=set()
    # Include sentence-final numerals for an explicit winner (e.g. pick one).
    for match in re.finditer(_LB+_NUM+_RB,heard):
        number=match[0];after=heard[match.end():];tail=after.lstrip();before=heard[:match.start()]
        if after and not after[0].isspace() and not re.match(r"[,.!?।]",after):continue
        if re.search(r"[₹$€£<>]\s*$",before) or re.match(r"[-–—/:%₹$€£]|\.\d|\d",tail) or _NON_SUBJECT.search(tail) or _UNITS.search(tail):continue
        if _SELECTED.match(tail):continue
        if number in ("do","दो") and (re.match(token(r"not|you|anything|something|this|that|it|so|what|then|and|aur|phir|और|फिर"),tail) or
            re.search(token(r"kar|bana|likh|khol|dekh|suna|कर|बना|लिख|खोल|देख")+r"\s*$",before)):continue
        if re.search(token(r"window|reviewed window|pinned window|result|page|source|विंडो|पेज|स्रोत")+r"\s*$",before):continue
        n=_number(number)
        if n is None:continue
        select_prefix=bool(_SELECT_PREFIX.search(before))
        if _CONSTRAINT_BEFORE.search(before) and not select_prefix:continue
        explicit_winner=bool(_WINNER.search(tail))
        # With discovery/retained candidates, a later explicit selection verb
        # is a different role even when it names the subject again.
        if select_prefix and (counts or prior or followup or explicit_winner or _WINNER_PRONOUN.search(tail)):
            selections.add(n);continue
        if (counts or prior or followup) and _POST_SELECT.search(tail):
            selections.add(n);continue
        if explicit_winner and (_SELECTION.search(before) or counts or prior or followup):
            selections.add(n);continue
        if (counts or prior or followup) and _TOP_SELECTION.search(before):
            selections.add(n);continue
        if not tail or re.match(r"[,.!?।]",tail):continue
        if before.strip() and not _INTRODUCER.search(before):
            # Hindi/Hinglish topic-first possessive phrase, only in a
            # deliberately addressed request with a subsequent discovery verb.
            if not (_REQUEST.search(before) and _TOPIC_BEFORE.search(before) and _POST_DISCOVERY.search(tail)):continue
        if re.match(r"(?:and|or|then|aur|phir|se|के|में|और|फिर|से)"+_RB,tail):continue
        counts.add(n)
        if select_prefix:selections.add(n)
    # An implicit singular winner has the same role, not a second candidate
    # count. Explicit "best course" and "best one" are equivalent here.
    if (counts or prior or followup) and re.search(token(r"(?:recommend|choose|pick|select|suggest)\s+(?:(?:me|us|the|a)\s+)*(?:best|most suitable|preferred)"),heard):
        selections.add(1)
    if _NEG_SELECT.search(heard) or _NEGATIVE_NOUN_SELECT.search(heard):
        selections.add(0)
    # Ordinal selection among research candidates is not a browser-result
    # ordinal and cannot be collapsed into an arbitrary single recommendation.
    if (counts or prior or followup) and _ORDINAL_SELECT.search(heard):ranked=True
    return CountIntent(frozenset(counts),frozenset(selections),ranked)

def subject_counts(text, *, prior=0, followup=False):
    return count_intent(text,prior=prior,followup=followup).candidates


def resolve_target(text, prior=0, *, reset=False, followup=False):
    """Bounded explicit candidate target, None for unsupported ambiguity."""
    counts=subject_counts(text,prior=prior,followup=followup)
    if len(counts)>1:return None
    if counts:
        count=next(iter(counts))
        return count if 1<=count<=4 else None
    return 0 if reset else prior


def resolve_recommendations(text, prior=None, *, candidate_prior=0, reset=False, followup=False):
    """Return (valid, optional requested recommendation count).

    The current reviewed comparison sink supports a single model recommendation.
    Multiple explicit winners are preserved as unsupported, never downgraded.
    """
    intent=count_intent(text,prior=candidate_prior,followup=followup)
    if len(intent.recommendations)>1:return False,None
    if intent.recommendations:
        count=next(iter(intent.recommendations))
        return 0<=count<=10,count
    return True,None if reset else prior

def denied_subject_operation(text):
    """A negated actual research/comparison intent must not become a task."""
    if type(text) is not str:return True
    heard=" ".join(unicodedata.normalize("NFKC",text).casefold().replace("’","'").split())
    return bool(re.search(token(r"(?:do not|don't|dont|never|not)\s+(?:find|search|research|list|compare|recommend|identify)|(?:find|search|compare|recommend|dhundo|dhoondo|dhundho|tulna)\s+(?:mat|nahi|nahin)|(?:mat|nahi|nahin)\s+(?:find|search|compare|recommend|dhundo|dhoondo|tulna)|(?:खोज|ढूंढ|ढूँढ|तुलना)\s*(?:मत|नहीं)|(?:मत|नहीं)\s*(?:खोज|ढूंढ|ढूँढ|तुलना)"),heard))

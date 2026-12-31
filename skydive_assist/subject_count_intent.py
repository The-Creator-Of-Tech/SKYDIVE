"""Bounded requested-candidate cardinality, separate from visited URLs.

This is a conservative lexical check on a semantic model proposal, not an
intent planner. Numerals in price, duration, source budgets, and selected
window references are not subject counts. Unknown/ambiguous quantities do
not mint a target or a larger browsing budget.
"""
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


def subject_counts(text, *, prior=0, followup=False):
    """Return explicitly recognizable candidate counts, not source counts.

    Empty means unspecified; multiple or out-of-range counts should lead to
    clarification, never truncation. A bare numeric correction can update an
    already pending candidate target only.
    """
    if type(text) is not str:return frozenset()
    heard=" ".join(unicodedata.normalize("NFKC",text).casefold().split())
    if (prior or followup) and _CORRECTION.fullmatch(heard):
        values=[_number(m[0]) for m in re.finditer(_LB+_NUM+_RB,heard)]
        return frozenset(v for v in values if v is not None)
    if not _ACTION.search(heard) and not ((prior or followup) and re.match(r"(?:(?:only|sirf|bas|just|केवल|सिर्फ|बस)\s+)?"+_NUM+r"\s+",heard)):return frozenset()
    counts=set()
    for match in _COUNT_WORD.finditer(heard):
        number=match[0].strip();tail=heard[match.end():];before=heard[:match.start()]
        if not tail or re.search(r"[₹$€£<>]\s*$",before) or re.match(r"[-–—/:.%₹$€£]|\d",tail) or _NON_SUBJECT.search(tail) or _UNITS.search(tail) or _CONSTRAINT_BEFORE.search(before):continue
        if _SELECTED.match(tail):continue
        # Avoid interpreting a product/version numeral as a cardinal target
        # ("Search Python 3 tutorials"). Require a quantity-introducing
        # context, bare fragment, or direct objective/action noun, rather
        # than any isolated numeral somewhere in the request.
        introducer=token(r"(?:find|list|identify|compare|recommend|suggest|select|choose|pick|research|search(?: for)?|show|give|need|want|look for|collect|fetch|of|me|for me|at least|exactly|only|just|top|best|sirf|bas|mere liye|mujhe|doondh|dhundo|dhundho|dhund|हमें|मुझे|मेरे लिए|केवल|सिर्फ|बस|ढूंढो|ढूँढो|खोजो|बताओ|चाहिए|चुनो|दिखाओ|bro|yar|yaar|cloudy)") +r"\s*(?:[, :]\s*)?$"
        if before.strip() and not re.search(introducer,before):continue
        if number in ("do","दो") and (re.match(token(r"not|you|anything|something|this|that|it|so|what|then|and|aur|phir|और|फिर"),tail) or
            re.search(token(r"kar|bana|likh|khol|dekh|suna|कर|बना|लिख|खोल|देख")+r"\s*$",before)):continue
        # A numeral in an ordinal/local reference, not a count of candidates.
        if re.search(token(r"window|reviewed window|pinned window|result|page|source|विंडो|पेज|स्रोत")+r"\s*$",before):continue
        # Numbered criteria, file names, or periods in quoted facts are
        # ambiguous; do not re-purpose them as candidate counts.
        if re.match(r"(?:and|or|then|aur|phir|se|के|में|और|फिर|से)"+_RB,tail):continue
        n=_number(number)
        if n is not None:counts.add(n)
    return frozenset(counts)


def resolve_target(text, prior=0, *, reset=False, followup=False):
    """Bounded explicit target, None for private/unsupported ambiguity."""
    counts=subject_counts(text,prior=prior,followup=followup)
    if len(counts)>1:return None
    if counts:
        count=next(iter(counts))
        return count if 1<=count<=4 else None
    return 0 if reset else prior


def denied_subject_operation(text):
    """A negated actual research/comparison intent must not become a task."""
    if type(text) is not str:return True
    heard=" ".join(unicodedata.normalize("NFKC",text).casefold().replace("’","'").split())
    return bool(re.search(token(r"(?:do not|don't|dont|never|not)\s+(?:find|search|research|list|compare|recommend|identify)|(?:find|search|compare|recommend|dhundo|dhoondo|dhundho|tulna)\s+(?:mat|nahi|nahin)|(?:mat|nahi|nahin)\s+(?:find|search|compare|recommend|dhundo|dhoondo|tulna)|(?:खोज|ढूंढ|ढूँढ|तुलना)\s*(?:मत|नहीं)|(?:मत|नहीं)\s*(?:खोज|ढूंढ|ढूँढ|तुलना)"),heard))

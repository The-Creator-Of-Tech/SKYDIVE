"""Independent lexical constraints for reviewed-source semantic proposals.

This is not the planner. The model still interprets natural intent; locally
recognizable source identities, exclusions, count and order must agree with
the exact typed proposal. Unknown aliases, contradictory scope or ambiguous
duplicates fail closed rather than expanding a pre-existing review.
"""
from dataclasses import dataclass
import re
import unicodedata


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC",text).casefold().replace("’","'").split())


# Unicode combining marks stay within Hindi words.
_LB=r"(?<![\w\u0900-\u097f])"
_RB=r"(?![\w\u0900-\u097f])"
def token(pattern):
    return _LB+r"(?:"+pattern+r")"+_RB

_ORD={
    "first":1,"one":1,"ek":1,"pehla":1,"pehli":1,"pehle":1,"पहला":1,"पहली":1,"पहले":1,"एक":1,
    "second":2,"two":2,"do":2,"dusra":2,"dusri":2,"doosra":2,"doosri":2,"dusre":2,"doosre":2,"दूसरा":2,"दूसरी":2,"दूसरे":2,"दो":2,
    "third":3,"three":3,"teen":3,"teesra":3,"teesri":3,"tisra":3,"tisri":3,"teesre":3,"तीसरा":3,"तीसरी":3,"तीसरे":3,"तीन":3,
    "fourth":4,"four":4,"char":4,"chaar":4,"chauthi":4,"chautha":4,"चौथा":4,"चौथी":4,"चार":4,
    "fifth":5,"five":5,"paanch":5,"panch":5,"पाँच":5,"पांच":5,"पाँचवीं":5,
    "sixth":6,"six":6,"seventh":7,"seven":7,"eighth":8,"eight":8,"ninth":9,"nine":9,"tenth":10,"ten":10,
}
_NUM=r"(?:\d+|"+ "|".join(sorted(map(re.escape,_ORD),key=len,reverse=True))+r")"
_ORDINAL=r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|pehl[ai]|dus[raei]+|doos[raei]+|tees[raei]+|tis[raei]+|chauth[ai]|पहला|पहली|पहले|दूसरा|दूसरी|दूसरे|तीसरा|तीसरी|तीसरे|चौथा|चौथी|पाँचवीं)"
_WINDOW=r"(?:windows?|विंडो|विण्डो|विंडोज़)"
_REVIEWED=r"(?:(?:reviewed|approved|pinned|selected|स्वीकृत|समीक्षित|अनुमोदित)\s+)*"
_REF_NOUN=r"(?:"+_WINDOW+r"|(?:apps?|ऐप))"
_GROUP=r"(?P<group>"+_NUM+r"(?:\s*(?:,|and|&|aur|और|or|ya|या)\s*"+_NUM+r")*)"
_EXCLUDE_BEFORE=token(r"(?:(?:do not|don't|dont|never|not)\s+(?:include|summarize|use|select|read|visit|open|touch|compare)|(?:exclude|except|excepting|skip|omit|ignore|without|leave out|leave|but not|not)|(?:mat|nahi|nahin)\s+(?:include|use|summarize|lo|lena|dekho)|(?:मत|नहीं)\s*(?:शामिल|लेना|देखना|सार)|बिना|छोड़कर|छोडकर|chhodkar|chhod ke|chhod do)")
_EXCLUDE_AFTER=token(r"(?:(?:include|use|summarize|select|read|lo|lena|dekho|dekhna|summarize karna|include karna|use karna)\s+(?:mat|nahi|nahin)(?:\s+karna)?|(?:mat|nahi|nahin)\s+(?:karna|karo|lo|lena|dekho|include|use)|(?:शामिल|सार|देख|ले|उपयोग)\s*(?:मत|नहीं)(?:\s*करना)?|(?:को\s*)?(?:छोड़|छोड|chhod|chhodo|chodo)\s*(?:दो|do)?|untouched|excluded|ignored)")
# A later contrast/step ends the preceding exclusion. Ordinary conjunctions
# within a list deliberately do not reset its scope.
_SPLIT=re.compile(r"[.;!?]+|"+token(r"(?:and then|then|phir|fir|फिर|इसके बाद|but|instead|lekin|लेकिन|बल्कि|परंतु)"))
_ORDER=re.compile(token(r"first|then|next|afterwards|after that|in order|before|pehle|pahle|phir|fir|पहले|फिर|इसके बाद")+r"|लेकर\s+|\b(?:then|phir|fir)\b")
_ALL=re.compile(token(r"(?:all|every|each|sabhi|saare|sare|sab|सभी|सारे|हर)\s+"+_REVIEWED+r"(?:windows?|apps?|sources?|screens?|विंडो|ऐप|स्रोत)"))
_ONLY=re.compile(token(r"only|just|sirf|bas|keval|केवल|सिर्फ|बस|मात्र"))
_COMPARE=re.compile(token(r"compar(?:e|es|ed|ing|ison|isons)|contrast|difference|differences|tulna|तुलना|अंतर|फर्क|मिलाओ|match"))
_NO_COMPARE=re.compile(token(r"(?:do not|don't|dont|never|not|no|without)\s+(?:compar\w*|contrast)|(?:compar\w*|contrast|tulna)\s+(?:(?:mat|nahi|nahin)(?:\s+(?:karna|karo|kar))?|(?:karna|karo)\s+(?:mat|nahi|nahin))|(?:mat|nahi|nahin)\s+(?:compare|tulna)|तुलना\s*(?:मत|नहीं)(?:\s*करना)?|(?:मत|नहीं)\s*तुलना|बिना तुलना"))
_NAMES=(("notepad",token(r"note\s*pad|नोटपैड")),("paint",token(r"(?:ms\s*)?paint|पेंट")),("calculator",token(r"calculator|calc|कैलकुलेटर")))
_COUNT=re.compile(_LB+r"(?P<count>\d+|one|single|two|both|three|four|ek|do|teen|char|chaar|एक|दो|तीन|चार)\s+"+_REVIEWED+r"(?:windows?|apps?|sources?|pages?|screens?|विंडो|ऐप|स्रोत|पेज)"+_RB)
_REF_AFTER=re.compile(_LB+_REVIEWED+_REF_NOUN+r"\s+(?:(?:number|no\.?|नंबर|संख्या)\s+)?"+_GROUP+_RB)
_REF_BEFORE=re.compile(_LB+r"(?P<group>"+_ORDINAL+r"(?:\s*(?:,|and|&|aur|और)\s*"+_ORDINAL+r")*)\s+"+_REVIEWED+_WINDOW+_RB)
_CURRENT=re.compile(token(r"(?:current (?:reviewed )?window|वर्तमान (?:स्वीकृत )?विंडो)"))
_ACTIVE=re.compile(token(r"(?:currently active (?:reviewed |approved |selected )?window|active (?:reviewed |approved |selected )?window|अभी की विंडो)"))
_BARE_ORDINAL=re.compile(_LB+r"(?P<group>"+_ORDINAL+r")\s+(?:one|वाले|वाली|वाला|mein|me|par|pe|में|पर)(?=\s|[,.!?;]|$)")
_GROUP_NUM=re.compile(_LB+_NUM+_RB)


def _number(value):
    if value.isdecimal():return int(value)
    return _ORD.get(value)


@dataclass(frozen=True)
class WindowIntent:
    requested: tuple[str,...]
    excluded: tuple[str,...]
    counts: frozenset[int]
    all_requested: bool
    exact: bool
    ordered: bool
    compare: str  # required, forbidden, unspecified, ambiguous
    invalid: bool
    recognizable: bool


def interpret(text, reviewed, active):
    """Recognize explicit local constraints; does not authorize anything."""
    heard=normalized(text)
    if re.search(_WINDOW,heard):
        heard=re.sub(token(r"all but"),"all windows except",heard)
        heard=re.sub(token(r"(?:all|every)\s+"+_REVIEWED+_WINDOW+r"\s+but"),"all windows except",heard)
    aliases={a for a,_ in reviewed}
    refs=[];invalid=False
    has_window=bool(re.search(_WINDOW,heard))
    counts=set()
    for match in _COUNT.finditer(heard):
        value=2 if match["count"]=="both" else 1 if match["count"]=="single" else _number(match["count"])
        if value is not None:counts.add(value)
    # Resolve explicit numbered and current aliases without using title,
    # visual order or arbitrary HWND. Pair scopes use unnumbered pinned alias.
    def alias_for(number):
        candidate="pinned window "+str(number)
        if number==1 and "pinned window" in aliases:return "pinned window"
        return candidate

    for clause in _SPLIT.split(heard):
        if not clause.strip():continue
        clause_refs=[]
        def add(a,b,alias):clause_refs.append((a,b,alias))
        after_numbers=tuple(_REF_AFTER.finditer(clause))
        for regex in (_REF_AFTER,_REF_BEFORE):
            for match in (after_numbers if regex is _REF_AFTER else regex.finditer(clause)):
                # A numbered noun dominates a leading temporal ordinal:
                # "पहले विंडो ३" means first do window 3, not window 1.
                if regex is _REF_BEFORE and any(match.start()<item.end() and match.end()>item.start() for item in after_numbers):continue
                group=match["group"];offset=match.start("group")
                for t in _GROUP_NUM.finditer(group):
                    n=_number(t[0])
                    if n is not None:add(offset+t.start(),offset+t.end(),alias_for(n))
        # Explicit "active window 1" belongs to numbered alias above; bare
        # active window resolves only the actual current local selection.
        for regex,alias in ((_CURRENT,"current window"),(_ACTIVE,active)):
            for match in regex.finditer(clause):
                if regex is _ACTIVE and re.match(r"\s+(?:"+_NUM+r")",clause[match.end():]):continue
                if any(a<match.end() and b>match.start() for a,b,_ in clause_refs):continue
                add(match.start(),match.end(),alias)
        if has_window:
            for match in _BARE_ORDINAL.finditer(clause):
                if any(a<match.end() and b>match.start() for a,b,_ in clause_refs):continue
                add(match.start(),match.end(),alias_for(_number(match["group"])))
        # Generic app names are not privileged target identity. A duplicated
        # name requires an explicit alias that disambiguates it in this turn.
        for name,pattern in _NAMES:
            for match in re.finditer(pattern,clause):
                targets={a for a,n in reviewed if n==name}
                explicit={a for _,_,a in clause_refs if a in targets}
                if len(targets)==1:alias=next(iter(targets))
                elif len(explicit)==1:alias=next(iter(explicit))
                else:invalid=True;continue
                # Same explicit alias and name describes one target.
                if alias not in explicit:add(match.start(),match.end(),alias)
        before=list(re.finditer(_EXCLUDE_BEFORE,clause))
        after=list(re.finditer(_EXCLUDE_AFTER,clause))
        # Common elliptical exclusion: "all windows except 3". The
        # bounded ordinal is resolved only inside an explicit window turn.
        if has_window:
            for marker in before:
                bare=re.match(r"\s+(?:"+_NUM+r")"+_RB,clause[marker.end():])
                if bare is not None:
                    token_text=bare[0].strip()
                    if not any(a<marker.end()+bare.end() and b>marker.end() for a,b,_ in clause_refs):
                        add(marker.end()+bare.start(),marker.end()+bare.end(),alias_for(_number(token_text)))
        for a,b,alias in sorted(clause_refs):
            # Local English preposition/verb and Hindi/Hinglish postposed
            # negation. Do not let 'do not compare' negate source collection.
            pre=any(m.end()<=a and not re.search(r"\bcompar\w*\b|तुलना",m[0]) and
                    not re.search(r",\s*(?:please\s+)?(?:summari[sz]e|read|use|include|select|visit|open|सार|शामिल)\b",clause[m.end():a]) for m in before)
            post=any(m.start()>=b and a>clause.rfind(",",0,m.start()) and not re.search(r"\bcompar\w*\b|तुलना",clause[b:m.end()]) for m in after)
            refs.append((alias,pre or post))
    # Distinct references are required by the native sequence vocabulary.
    # Repeated mention of the same target without an explicit separate
    # summarize instruction is harmless; duplicated actual source actions
    # are independently rejected by selected_sequence_kinds.
    requested=tuple(dict.fromkeys(a for a,neg in refs if not neg))
    excluded=tuple(dict.fromkeys(a for a,neg in refs if neg))
    invalid|=bool(set(requested)&set(excluded) or any(a not in aliases for a,_ in refs))
    no_compare=bool(_NO_COMPARE.search(heard))
    remaining=_NO_COMPARE.sub(" ",heard)
    yes_compare=bool(_COMPARE.search(remaining))
    compare="ambiguous" if no_compare and yes_compare else "forbidden" if no_compare else "required" if yes_compare else "unspecified"
    all_requested=bool(_ALL.search(heard))
    exact=bool(requested or all_requested)
    ordered=bool(_ORDER.search(heard) or (has_window and re.search(r"लेकर|jaake|ja kar|jake|वापस",heard)))
    positives=[a for a,neg in refs if not neg]
    if ordered and len(positives)>len(requested) and re.search(token(r"again|repeat|dobara|phirse|दोबारा|फिर से"),heard):invalid=True
    recognizable=bool(refs or counts or all_requested or (has_window and (_ONLY.search(heard) or _COMPARE.search(heard))))
    return WindowIntent(requested,excluded,frozenset(counts),all_requested,exact,ordered,compare,invalid,recognizable)


def matches(intent, collected, aliases, *, compared):
    """Exact independently grounded proposal, never a grant."""
    if intent.invalid or intent.compare=="ambiguous":return False
    if type(collected) is not tuple or len(set(collected))!=len(collected):return False
    selected=set(collected);required=set(intent.requested);excluded=set(intent.excluded)
    if not selected<=set(aliases) or selected&excluded or not required<=selected:return False
    if intent.counts and intent.counts!={len(collected)}:return False
    if intent.all_requested and selected!=set(aliases)-excluded:return False
    if intent.exact and not intent.all_requested and selected!=required:return False
    if intent.ordered and tuple(a for a in collected if a in required)!=intent.requested:return False
    if intent.compare=="forbidden" and compared:return False
    if intent.compare=="required" and not compared:return False
    return True

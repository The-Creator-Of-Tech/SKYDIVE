"""Deterministic, targeted amendments to previously stated requirements.

The model proposes edits but cannot silently delete unrelated constraints.
Literal anchors are conservative authorization evidence, not a multilingual
semantic classifier. Unresolved paraphrases must clarify rather than erase.
"""
import re
import unicodedata


def norm(value):
    return " ".join(unicodedata.normalize("NFKC",value).casefold().split())


def _anchor(value):
    boundary=r"[\w\u0300-\u036f\u0900-\u0903\u093a-\u094f\u0951-\u0957\u0962-\u0963]"
    return r"(?<!"+boundary+r")"+re.escape(norm(value))+r"(?!"+boundary+r")"


_TARGET_END=r"(?=$|\s*[,;.!]|\s+(?:constraint|criterion|requirement|preference|filter|from|and|aur|or|but|और|फ़िल्टर|फिल्टर|शर्त|मानदंड|आवश्यकता|पसंद)(?=\s|$|[,;.!]))"


def _match(text,pattern):
    return bool(re.search(pattern,norm(text),flags=re.UNICODE))


def affirmative_edit(text):
    """Reject conditional, quoted/hypothetical and negated edit instructions.

    Keep affirmative contrast `not X but Y` (not + value, not edit verb).
    This deliberately refuses uncertain phrasing rather than granting a loss.
    """
    n=norm(text)
    if ("?" in n or re.search(r"\b(?:if|unless|whether|suppose|hypothetical|hypothetically|imagine|example|maybe|perhaps|agar|maan lo|socho)\b|यदि|अगर|मान लो|कल्पना|उदाहरण",n)):
        return False
    if re.search(r"\b(?:don't|dont|do not|never|not|must not|should not)\s+(?:(?:want|need|intend|plan)\s+to\s+)?(?:remove|drop|omit|forget|replace|change|switch|include|allow|exclude|make|mark|treat|set|prefer)\b|\b(?:mat|nahi)\s+(?:hatao|hata|hatana|badlo|badal|rakho|include|exclude|change|remove|chhodo|chodo)\b|\b(?:hatao|hata|badlo|badal|rakho|include|exclude|change|remove|chhodo|chodo)\s+(?:mat|nahi)\b|(?:मत|नहीं)\s*(?:हटा|हटाओ|बदल|बदलो|शामिल|रख|छोड़|छोड़|छोड़ो|छोड़ो)|(?:हटा|हटाओ|बदल|बदलो|शामिल|रख|छोड़|छोड़|छोड़ो|छोड़ो)\s*(?:मत|नहीं)",n):
        return False
    if re.match(r"^[\"“‘']|^(?:he said|she said|they said|someone said|quoted|quote)\b",n):return False
    return True


def amendment_marker(text):
    return affirmative_edit(text) and _match(text,r"\b(?:replace|change|remove|drop|omit|instead of|rather than|no longer|optional|not required|not mandatory|prefer|exclude|ki jagah|ke badle|hata do|chhodo|chodo|chhod do|chod do|mat rakho|zaroori nahi)\b|की जगह|के बजाय|हटा दो|छोड़ो|छोड़ो|छोड़ दो|छोड़ दो|जरूरी नहीं|ज़रूरी नहीं|वैकल्पिक|मत रखो")


def explicit_replacement(text,old,new):
    if not old or not new or norm(old)==norm(new) or not affirmative_edit(text):return False
    a,b=_anchor(old),_anchor(new)
    patterns=(
        r"\b(?:replace|change|switch)\s+"+a+r"\s+(?:with|to|for)\s+"+b,
        r"\binstead of\s+"+a+r"\s*[,;:]?\s*(?:use|choose|prefer|want|require)?\s*"+b,
        b+r"\s+(?:instead of|rather than)\s+"+a,
        r"\bnot\s+"+a+r"\s*(?:,|but|rather)\s*"+b,
        a+r"\s+(?:ki jagah|ke badle|ke bajaye|ke bajaay|की जगह|के बदले|के बजाय|हटाकर)\s+"+b,
        a+r"\s+(?:nahi|नहीं)\s*[,;:]?\s*"+b,
    )
    return any(_match(text,p) for p in patterns)


def explicit_removal(text,target):
    if not target or not affirmative_edit(text):return False
    a=_anchor(target)
    patterns=(
        r"\b(?:remove|drop|omit|forget|chhodo|chodo)\s+(?:the\s+)?"+a+_TARGET_END,
        r"(?:छोड़ो|छोड़ो|छोड़ दो|छोड़ दो)\s+"+a+_TARGET_END,
        a+r"\s+(?:is\s+)?(?:no longer required|not required|not needed|not necessary)",
        r"\bno need for\s+"+a+_TARGET_END,
        a+r"\s+(?:hata do|hatao|hatado|chhodo|chodo|mat rakho|ki zarurat nahi|zaroori nahi|की जरूरत नहीं|की ज़रूरत नहीं|हटा दो|हटाओ|छोड़ो|छोड़ो|छोड़ दो|छोड़ दो|मत रखो|जरूरी नहीं|ज़रूरी नहीं)",
    )
    return any(_match(text,p) for p in patterns)


def explicit_relaxation(text,target):
    if not target or not affirmative_edit(text):return False
    a=_anchor(target)
    patterns=(
        r"\b(?:make|mark|treat|set)\s+"+a+r"\s+(?:optional|preferred|a preference|soft)",
        a+r"\s+(?:is\s+)?(?:optional|preferred|a preference|not mandatory|not required|zaroori nahi|जरूरी नहीं|ज़रूरी नहीं|वैकल्पिक)",
        r"\b(?:prefer|ideally)\s+"+a+r"\s*(?:,?\s*(?:but not required|not mandatory|if available))",
        a+r"\s+(?:optional rakho|preference rakho|pasand hai par zaroori nahi)",
    )
    return any(_match(text,p) for p in patterns)


def explicit_strengthen(text,target):
    if not target or not affirmative_edit(text):return False
    a=_anchor(target)
    return any(_match(text,p) for p in (
        r"\b(?:only|must be|require|mandatory)\s+"+a+_TARGET_END,
        a+r"\s+(?:is mandatory|is required|must be included|zaroori hai|hi chahiye|ही चाहिए|जरूरी है|ज़रूरी है)",
        r"(?:सिर्फ|केवल)\s+"+a+_TARGET_END,
    ))


def explicit_exclusion(text,target):
    if not target or not affirmative_edit(text):return False
    a=_anchor(target)
    return any(_match(text,p) for p in (r"\b(?:exclude|without|no)\s+"+a+_TARGET_END,a+r"\s+(?:mat|nahi|नहीं|मत)",r"(?:बिना|नहीं)\s+"+a))


def explicit_include(text,target):
    if not target or not affirmative_edit(text):return False
    a=_anchor(target)
    return any(_match(text,p) for p in (r"\b(?:allow|include|accept)\s+"+a+_TARGET_END,a+r"\s+(?:allowed|include karo|bhi chalega|भी चलेगा|शामिल करो)"))


def targeted_loss_allowed(text,lost,added):
    """Each lost literal requires its own explicit removal or replacement.

    A relaxation may retain a literal as a preference only when its exact
    value and a preference modifier are present in the proposed replacement.
    """
    if lost and not affirmative_edit(text):return False
    used=set()
    for old in lost:
        replacement=next((new for new in added if new not in used and explicit_replacement(text,old,new)),None)
        if replacement is not None:used.add(replacement);continue
        if explicit_removal(text,old):continue
        if explicit_relaxation(text,old):
            replacement=next((new for new in added if new not in used and norm(new) in (norm(old)+" preferred",norm(old)+" optional",norm(old)+" preference","prefer "+norm(old))),None)
            if replacement is not None:used.add(replacement);continue
        return False
    return True



def explicit_reset(text):
    """Recognize an affirmative whole-objective discard, never a narrow edit.

    Bare Hindi/Hinglish discard words are accepted only when standalone.
    A following named filter/criterion is not permission to clear unrelated
    conditions. This conservatively asks for clarification on uncertain forms
    rather than inferring reset from a model-proposed replacement.
    """
    if not affirmative_edit(text):return False
    n=norm(text).strip()
    n=re.sub(r"^(?:(?:please|kindly|actually|कृपया)\s+)+","",n)
    n=n.rstrip(" .!")
    # An explicit standalone cancel/discard does address the pending
    # objective as a whole; a target-bearing phrase needs its own evidence.
    if re.fullmatch(r"(?:new task|start over|start again|start a new task|chhodo|chodo|"
                    r"chhod do|chod do|छोड़ो|छोड़ो|छोड़ दो|छोड़ दो|नया काम|नया टास्क)",n):
        return True
    # Whole-objective nouns must be explicit; do not match "previous task's
    # filter", "new task criterion", or "chhodo Hindi filter".
    whole=(
        r"(?:forget|discard|abandon|cancel)\s+(?:(?:the|that|this|my|previous|current|old|entire|whole)\s+)*"
        r"(?:task|objective|request)",
        r"(?:chhodo|chodo|chhod do|chod do)\s+(?:(?:purana|pichla|pichhla|poora|pura|previous|current)\s+)"
        r"(?:task|kaam|objective|request)",
        r"(?:(?:purana|pichla|pichhla|poora|pura|previous|current)\s+)(?:task|kaam|objective|request)"
        r"\s+(?:chhodo|chodo|chhod do|chod do)",
        r"(?:(?:पुराना|पिछला|पूरा|वर्तमान)\s+)(?:काम|टास्क|उद्देश्य|अनुरोध)\s+(?:छोड़ो|छोड़ो|छोड़ दो|छोड़ दो)",
        r"(?:छोड़ो|छोड़ो|छोड़ दो|छोड़ दो)\s+(?:(?:पुराना|पिछला|पूरा|वर्तमान)\s+)(?:काम|टास्क|उद्देश्य|अनुरोध)",
        r"(?:ab\s+)?naya\s+(?:task|kaam|objective|request)",
        r"(?:अब\s+)?नया\s+(?:काम|टास्क|उद्देश्य|अनुरोध)(?:\s+शुरू करो)?",
        r"start a new task|new task|start over|start again",
    )
    # Allow an explicit separated next objective, but not a trailing noun
    # that modifies the reset target. Speech without punctuation may supply
    # affirmative coordination (e.g. "forget previous task and find ...").
    suffix=r"(?:$|\s*[:,;.!]\s*\S.*$|\s+(?:and then|and|then|aur|phir|और|फिर)\s+\S.*$)"
    return any(re.fullmatch(r"(?:"+p+r")"+suffix,n) for p in whole)

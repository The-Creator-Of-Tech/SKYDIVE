"""Deterministic, conservative eligibility checks over exact candidate evidence.

Predicates are reviewed local data, not model output authority. They evaluate
explicit labelled/candidate-bound claims and simple numeric bounds; arbitrary
semantic entailment is deliberately UNKNOWN. Neither observed claims nor a
satisfied predicate independently verify public claims are true.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
import unicodedata

from .session import Rejected
from .language_labels import named_language_prefix, language_name_id


@dataclass(frozen=True, slots=True)
class EligibilityConstraint:
    criterion_id: str
    strength: str  # hard / soft / exclude
    relation: str  # equals / includes / at_most / at_least
    value: str
    unit: str = ""


@dataclass(frozen=True, slots=True)
class ConstraintAssessment:
    subject_id: str
    constraint: EligibilityConstraint
    state: str  # satisfied / violated / unknown / conflict


@dataclass(frozen=True, slots=True)
class CriterionDisagreement:
    subject_id: str
    criterion_id: str
    evidence: tuple[tuple[str,str],...]  # exact source ID / original visible snippet


MAX_CONSTRAINTS = 12
STRENGTHS = frozenset(("hard", "soft", "exclude"))
RELATIONS = frozenset(("equals", "includes", "at_most", "at_least"))
STATES = frozenset(("satisfied", "violated", "unknown", "conflict"))


def _norm(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _plain(value, length, empty=False):
    return (type(value) is str and len(value) <= length and (empty or bool(value.strip()))
            and value == value.strip() and all(ch.isprintable() and unicodedata.category(ch) != "Cf" for ch in value))


def _has(text, phrase):
    # Whole Unicode token/phrase matching, no fixed names or language tables.
    # Mark categories are included so a Hindi vowel mark is not a boundary.
    def token(ch):
        return ch == "_" or ch.isalnum() or unicodedata.category(ch).startswith("M")
    at = 0
    while (start := text.find(phrase,at)) >= 0:
        end = start+len(phrase)
        if (start == 0 or not token(text[start-1])) and (end == len(text) or not token(text[end])):
            return True
        at = start+1
    return False


def _number(value):
    # Explicit decimal only, no arithmetic/rounding or ambiguous separators.
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,6})?",value): return None
    try: return Decimal(value)
    except InvalidOperation: return None


def _unit(value):
    value = _norm(value)
    # No currency conversion. This merely canonicalizes common surface forms.
    for aliases,canonical in ((("₹","inr","rupee","rupees"),"inr"),
                              (("$","usd","dollar","dollars"),"usd"),
                              (("hour","hours","hr","hrs"),"hour"),
                              (("minute","minutes","min","mins"),"minute"),
                              (("day","days"),"day"),
                              (("w","watt","watts"),"watt"),
                              (("kg","kilogram","kilograms"),"kg")):
        if value in aliases:return canonical
    # Generic units must be literal, not assumed convertible.
    return value


_PRICE = frozenset(("price","cost","fee","fees","pricing","शुल्क","कीमत","दाम","मूल्य"))
_LANGUAGE = frozenset(("language","instruction language","teaching language","audio language","भाषा","शिक्षण भाषा"))
_LEVEL = frozenset(("difficulty","level","experience level","skill level","suitability","कठिनाई","स्तर"))
_DURATION = frozenset(("duration","length","time","अवधि","समय"))
_FREE = r"(?:free(?: of charge| to use)?|no charge|at no cost|zero cost|निःशुल्क|नि:शुल्क|मुफ़्त|मुफ्त|मुफ़्त|muft|फ्री)"
_BEGINNER = r"(?:beginners?|beginner[- ]friendly|introductory|entry[- ]level|novice|शुरुआती|प्रारंभिक|शुरुआती स्तर)"
_EXPERT = r"(?:advanced|experts?|expert[- ]only|professional[- ]level|उन्नत|विशेषज्ञ)"
_HARD_MARK = r"(?:only|strictly|must|required|no|without|सिर्फ|केवल|अनिवार्य|sirf|bas)"


def validated_constraints(constraints, criteria):
    if type(constraints) is not tuple or len(constraints)>MAX_CONSTRAINTS:
        raise Rejected("SUBJECT-COMPARE: Invalid locally reviewed eligibility constraints.")
    ids = {f"criterion {i}" for i in range(1,len(criteria)+1)}
    seen = set()
    for c in constraints:
        if (type(c) is not EligibilityConstraint or type(c.criterion_id) is not str or c.criterion_id not in ids
                or type(c.strength) is not str or c.strength not in STRENGTHS
                or type(c.relation) is not str or c.relation not in RELATIONS
                or not _plain(c.value,120) or not _plain(c.unit,40,True)):
            raise Rejected("SUBJECT-COMPARE: Invalid locally reviewed eligibility constraint.")
        numeric = c.relation in ("at_most","at_least")
        if numeric != bool(c.unit) or (numeric and _number(c.value) is None):
            raise Rejected("SUBJECT-COMPARE: Explicit numeric value and unit required for bounds.")
        key=(c.criterion_id,c.strength,c.relation,_norm(c.value),_unit(c.unit))
        if key in seen: raise Rejected("SUBJECT-COMPARE: Duplicate eligibility constraint.")
        seen.add(key)
    return constraints


def legacy_is_strict(objective):
    return bool(re.search(r"(?<!\w)"+_HARD_MARK+r"(?!\w)",_norm(objective)))


def _canonical_constraint_value(value,label):
    value=_norm(value)
    if label in _PRICE and re.fullmatch(_FREE,value):return "free"
    if label in _LEVEL and re.fullmatch(_BEGINNER,value):return "beginner"
    if label in _LEVEL and re.fullmatch(_EXPERT,value):return "expert"
    return value


def covers_legacy_hard(candidate, required, criteria):
    if candidate.criterion_id!=required.criterion_id or candidate.strength!="hard":return False
    label=_norm(criteria[int(required.criterion_id.split()[-1])-1])
    if _canonical_constraint_value(candidate.value,label)!=_canonical_constraint_value(required.value,label):
        return False
    if _unit(candidate.unit)!=_unit(required.unit):return False
    # Equality is at least as strict as inclusion. Price free/paid is a
    # canonical scalar even if the reviewed operator was called includes.
    return (candidate.relation==required.relation or
            (required.relation=="includes" and candidate.relation=="equals") or
            (label in _PRICE and {candidate.relation,required.relation}=={"equals","includes"}))


def covers_legacy_requirement(candidate,required,criteria,*,strict):
    """Do not drop a recognized condition merely because other typed rules exist.

    A genuinely reviewed soft rule may cover unmarked compatibility inference;
    explicit strict wording still requires a compatible hard predicate.
    """
    if not strict and candidate.strength=="soft":
        candidate=EligibilityConstraint(candidate.criterion_id,"hard",candidate.relation,candidate.value,candidate.unit)
    return covers_legacy_hard(candidate,required,criteria)


def legacy_constraints(objective, criteria):
    """Compatibility for older untyped requests with explicit strict qualifiers.

    This is a deliberately narrow grammar, not the semantic intent engine.
    A language label is captured from the user's phrase, never guessed from a
    list of languages. Unrecognized/ambiguous strict language yields blocked
    legacy recommendation rather than silently dropping filters. New callers
    must submit exact typed reviewed predicates.
    """
    obj=_norm(objective)
    strict=legacy_is_strict(objective)
    by_type = {}
    for i, label in enumerate(criteria,1):
        label=_norm(label)
        for category,aliases in (("price",_PRICE),("language",_LANGUAGE),("level",_LEVEL)):
            if label in aliases:
                if category in by_type:return (),True
                by_type[category]=f"criterion {i}"
    constraints=[]
    free=re.search(r"(?<!\w)" + _FREE + r"(?!\w)",obj)
    level=re.search(r"(?<!\w)" + _BEGINNER + r"(?!\w)",obj)
    if "price" in by_type and free:
        constraints.append(EligibilityConstraint(by_type["price"],"hard","equals","free"))
    if "level" in by_type and level:
        constraints.append(EligibilityConstraint(by_type["level"],"hard","includes","beginner"))
    if "language" in by_type:
        lang=None
        # Generic language value explicitly qualified "language: ...", "in X",
        # or between two explicitly recognizable requirement adjectives.
        explicit=re.search(r"(?:\b(?:language|taught in|instruction in)\s*[:=]?\s*|\b(?:in)\s+)([^,.;\s]+)",obj)
        if explicit:lang=explicit.group(1)
        elif free and level and free.end()<level.start():
            middle=obj[free.end():level.start()].strip(" -,:")
            if middle and re.fullmatch(r"[^\W\d_]+(?:[ -][^\W\d_]+){0,2}",middle):
                lang=middle
        if lang:constraints.append(EligibilityConstraint(by_type["language"],"hard","equals",lang))
    # Do not silently drop any listed criterion in legacy strict requests.
    # Generic typed requests are required for other objectives or numeric limits.
    covered={c.criterion_id for c in constraints}
    expected={f"criterion {i}" for i in range(1,len(criteria)+1)}
    return tuple(constraints), strict and covered!=expected



def preserves_recognized_requirements(objective, criteria, requirements):
    """Conservative modern proposal guard over locally recognized qualifiers.

    Reuse the same price/level/language vocabulary as the evidence validator,
    but also detect a recognized qualifier whose criterion label was omitted.
    This cannot establish completeness for arbitrary natural-language intent;
    unfamiliar or ambiguous qualifiers still require exact local review.
    """
    text=_norm(objective)
    # A simple negative language clause is not a positive quality. The
    # current single-language qualifier contract does not reliably parse
    # its interaction with arbitrary language alternatives and corrections;
    # require clarification rather than accept/invert/omit the exclusion.
    for negative in re.finditer(r"\b(?:not\s+(?:available\s+|taught\s+|instructed\s+)?in|except\s+in)\s+",text):
        if named_language_prefix(text[negative.end():]):return False
    # Compatibility language parsing also accepts a bare "in X". At proposal
    # time the transcript may mention a location, file or limit, so enforce
    # only an explicit language marker or an explicit strict "only in X".
    language=None
    explicit=re.search(r"\b(?:taught\s+in|instruction\s+in|language\s*[:=]|language\s+(?:must be|should be|is))\s*",text)
    if explicit is not None:
        tail=text[explicit.end():];match=re.match(r"[^,.;\s]+",tail)
        language=named_language_prefix(tail) or (match.group(0) if match else None)
    if language is None:
        # Distinguish an independently known ISO language label from a
        # location without title-specific names or model interpretation.
        strict_in=re.search(r"\b(?:only|strictly)\s+in\s+",text)
        if strict_in is not None:
            tail=text[strict_in.end():];language=named_language_prefix(tail)
            # Explicit language criterion can disambiguate an unlisted label.
            if language is None and any(_norm(label) in _LANGUAGE for label in criteria):
                match=re.match(r"[^,.;\s]+",tail);language=match.group(0) if match else None
        for cue in re.finditer(r"(?<!\w)(?:sirf|keval|सिर्फ|केवल)\s+",text):
            tail=text[cue.end():];label=named_language_prefix(tail)
            if label and re.match(r"\s+(?:mein|me|में|wale|wali|walon|वाले|वाली|वालों)(?!\w)",tail[len(label):]):
                language=label;break
    if language is None:
        # A qualified availability clause or short follow-up with explicit
        # exclusivity ("only Spanish ones") also denotes a requested
        # language when the following label is independently recognized.
        for cue in re.finditer(r"\b(?:available\s+in|only|strictly)\s+",text):
            tail=text[cue.end():];label=named_language_prefix(tail)
            if label and ("available" in cue.group(0) or re.match(r"\s+(?:ones?|language)(?!\w)",tail[len(label):])):
                language=label;break
    # Natural requests also place exclusivity after the language name
    # (e.g. "French only") or describe availability in that language
    # using Hindi/Hinglish word order. Look only at exact ISO labels and
    # an adjacent, independently recognizable qualifier. Do not equate
    # a location, generic "in X", or arbitrary topic with a language.
    known=[]; joined=[]
    for start in re.finditer(r"(?<!\w)[^\W\d_]",text):
        at=start.start()
        if at and unicodedata.category(text[at-1]).startswith("M"):
            continue
        tail=text[at:];label=named_language_prefix(tail)
        if not label:continue
        after=tail[len(label):]
        if re.match(r"\s+(?:only|strictly)(?!\w)|\s+(?:mein|me|में)\s+(?:available|uplabdh|milte|milti|milta|उपलब्ध|मिलते|मिलती|मिलता)(?!\w)",after):
            known.append(label)
        connector=re.match(r"\s+(?:and|or|ya|aur|या|और)\s+",after)
        if connector:
            second=named_language_prefix(after[connector.end():])
            if second:joined.append((language_name_id(label),language_name_id(second)))
    if language is not None:known.append(language)
    ids={language_name_id(label) or label for label in known}
    if len(ids)>1:return False
    if known:
        language=known[0]
        # The current scalar language predicate cannot express a conjunction
        # or alternative. Clarify rather than silently selecting one.
        if any(a!=b and (a in ids or b in ids) for a,b in joined):return False
    legacy,_=legacy_constraints(text,("price","difficulty"))
    if language is not None:
        legacy=(*legacy,EligibilityConstraint("criterion 3","hard","equals",language))
    categories=(_PRICE,_LEVEL,_LANGUAGE)
    for required in legacy:
        index=int(required.criterion_id.split()[-1])-1
        if index==0:
            # A specifically free adjunct does not establish that the subject
            # itself is free. If every free mention is such an adjunct, leave
            # that distinct property to the reviewed predicate.
            free_mentions=tuple(re.finditer(r"(?<!\w)"+_FREE+r"(?!\w)",text))
            if free_mentions and all(re.match(r"\s+(?:trial|sample|shipping|delivery|certificate|cancellation|demo|tier)(?!\w)",text[m.end():]) for m in free_mentions):
                continue
        matching=[f"criterion {i}" for i,label in enumerate(criteria,1) if _norm(label) in categories[index]]
        if len(matching)!=1:return False
        local=EligibilityConstraint(matching[0],required.strength,required.relation,required.value,required.unit)
        # A nearby explicit preference is reviewed as such. Unmarked user
        # qualifiers like "free" and "beginner" must remain hard conditions.
        value=required.value
        qualifier=(_FREE if index==0 else _BEGINNER if index==1 else re.escape(value))
        preferred=bool(re.search(r"(?<!\w)(?:prefer|ideally|optional|if possible)\s+(?:(?:in|a|an)\s+)?"+qualifier+r"(?!\w)",text))
        def covers(candidate):
            # Only exact independent registered aliases can substitute a
            # script spelling here. The report still validates its exact
            # reviewed predicate evidence.
            if index==2:
                label_id=language_name_id(local.value)
                if label_id and language_name_id(candidate.value)==label_id:
                    candidate=EligibilityConstraint(candidate.criterion_id,candidate.strength,candidate.relation,local.value,candidate.unit)
            return covers_legacy_requirement(candidate,local,criteria,strict=not preferred)
        if not any(covers(candidate) for candidate in requirements):return False
    return True


def _candidate_tail(quote, name):
    quote=_norm(quote);name=_norm(name)
    if not _has(quote,name): return ""
    # First exact name occurrence; ambiguous multiple mentions are not parsed.
    if quote.count(name)!=1:return ""
    return quote.split(name,1)[1].strip(" :—–-")


def _label_values(tail, label):
    # Bound explicit labelled values, preserving decimals and repeated labels
    # (including contradictions on the same captured line).
    pat=r"(?:^|[,;])\s*"+re.escape(label)+r"\s*(?::|=|\bis\b)\s*([^,;!\n]+)"
    return tuple(m.group(1).strip() for m in re.finditer(pat,tail,re.I))


def _cut_other_attribute(value):
    # Avoid absorbing the next independent criterion clause.
    return re.split(r"\s+and\s+(?:suitable|designed|intended|for|priced|costs|lasts|taught|available|includes|uses)\b|[,;]",value,maxsplit=1)[0].strip(" .")


def _label_claims(tail, label):
    values=_label_values(re.sub(r"^(?:has|with)\s+","",tail),label)
    return tuple(_cut_other_attribute(v) for v in values if _cut_other_attribute(v))


def _numeric_claims(tail,label):
    values=list(_label_claims(tail,label))
    if label in _PRICE:
        values.extend(_cut_other_attribute(m.group(1)) for m in re.finditer(
            r"(?:^|[,;]\s*|\s+and\s+)(?:(?:is )?priced at|costs?|fee is)\s+([^,;]+)",tail))
    if label in _DURATION:
        values.extend(_cut_other_attribute(m.group(1)) for m in re.finditer(
            r"(?:^|[,;]\s*|\s+and\s+)(?:lasts|takes|duration is)\s+([^,;]+)",tail))
    result=[]
    for value in values:
        m=re.fullmatch(r"(₹|\$)\s*([0-9]+(?:\.[0-9]+)?)",value)
        if m:
            result.append((_number(m.group(2)),_unit(m.group(1))))
            continue
        m=re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([^\d\s][^,;.]{0,38})",value)
        if m:result.append((_number(m.group(1)),_unit(m.group(2))))
    return tuple(result)


def _semantic_claims(tail,label):
    """Return explicit normalized category values; no broad inference."""
    values=list(_label_claims(tail,label))
    if label in _PRICE:
        # A bare word "free" is insufficient: "free certificate/trial/sample"
        # must not be confused with free eligibility for the subject.
        free=re.search(r"(?:^|[,;]\s*|\s+and\s+)(?:is\s+)?"+_FREE+r"(?=$|\s*[,;.!]|\s+and\s+)",tail)
        if free:values.append("free")
        if re.search(r"(?:^|[,;]\s*|\s+and\s+)(?:is\s+)?(?:not free|paid|requires payment|chargeable)(?=$|\s*[,;.!]|\s+and\s+)",tail):
            values.append("paid")
        for number in _numeric_claims(tail,label):
            if number[0] is not None:values.append("free" if number[0]==0 else "paid")
    elif label in _LANGUAGE:
        for match in re.finditer(r"(?:^|[,;]\s*|\s+and\s+)(?:is\s+)?(?:taught|spoken|delivered|instruction)\s+(?:only\s+)?in\s+([^,;]+)",tail):
            values.append(_cut_other_attribute(match.group(1)).removesuffix(" only"))
    elif label in _LEVEL:
        if re.search(r"(?:^|[,;]\s*|\s+and\s+)(?:is\s+)?(?:(?:suitable|designed|intended)\s+for\s+|for\s+)?"+_BEGINNER+r"(?=$|\s*[,;.!]|\s+and\s+|\s+only\b)",tail):
            values.append("beginner")
        if re.search(r"(?:^|[,;]\s*|\s+and\s+)(?:is\s+)?(?:(?:suitable|designed|intended)\s+for\s+|for\s+)?"+_EXPERT+r"(?=$|\s*[,;.!]|\s+and\s+|\s+only\b)",tail):
            values.append("expert")
    # Canonicalize generic common price/skill phrases only; language values
    # remain arbitrary exact text provided by user/evidence.
    result=[]
    for value in values:
        value=_norm(value).strip(" .")
        if label in _PRICE:
            if re.fullmatch(_FREE,value):value="free"
            else:
                # Explicit numeric price in a labelled category is equivalent
                # to the same independently recognized zero/nonzero price.
                m=re.fullmatch(r"(?:₹|\$)\s*([0-9]+(?:\.[0-9]+)?)|([0-9]+(?:\.[0-9]+)?)\s*(?:rupees?|inr|usd|dollars?|₹|\$)",value)
                if m:
                    amount=_number(m.group(1) or m.group(2))
                    if amount is not None:value="free" if amount==0 else "paid"
        if label in _LANGUAGE and re.search(r"\b(?:subtitles?|captions?|transcript|translations?|translated|dubbed)\b",value):continue
        if label in _LEVEL and re.fullmatch(_BEGINNER,value):value="beginner"
        if label in _LEVEL and re.fullmatch(_EXPERT,value):value="expert"
        if value and value not in result:result.append(value)
    return tuple(result)


def _verdict(claims, c, label):
    """True/False predicates for *explicit observations*; uncertain -> None."""
    target=_norm(c.value)
    if label in _PRICE and re.fullmatch(_FREE,target):target="free"
    if label in _LEVEL and re.fullmatch(_BEGINNER,target):target="beginner"
    if label in _LEVEL and re.fullmatch(_EXPERT,target):target="expert"
    values=[]
    compared=[]
    for value in claims:
        if c.relation in ("at_most","at_least"):
            if value is None or value[0] is None or value[1]!=_unit(c.unit):continue
            n=_number(c.value)
            if n is None:continue
            values.append(value[0]<=n if c.relation=="at_most" else value[0]>=n)
            compared.append(value)
            continue
        if value.startswith(("unknown","unclear","uncertain","not stated","not specified","unspecified","n/a","not available","unavailable")):continue
        if label in _PRICE:
            # "Free trial"/"free certificate" is no evidence of the subject's
            # price eligibility even if the requested operator is includes.
            if target in ("free","paid") and value not in ("free","paid"):
                continue
            values.append(value==target)
            compared.append(value)
        elif c.relation=="equals":
            values.append(value==target)
            compared.append(value)
        elif c.relation=="includes":
            # Only exact positive members, explicit contains <literal>, or
            # independently parsed canonical categories count. Mere substring
            # presence cannot establish eligibility ("closed on Sunday",
            # "offline unavailable", "wheelchair access prohibited", etc.).
            direct_negative=(re.fullmatch(r"(?:not|no|without|except|नहीं)\s+"+re.escape(target),value)
                             or value==target+"-free")
            if direct_negative:
                values.append(False)
                continue
            if re.search(r"(?:^|\s)(?:not|no|without|except|नहीं)\b",value):
                continue
            members=[m.strip() for m in re.split(r"\s+and\s+|\s*/\s*",value)]
            explicit_member=(target in members and (
                label in (_LEVEL|_LANGUAGE|_PRICE)
                or len(members)==1
                or all(m==target or (m.isalpha() and not _has(m,target)) for m in members)))
            if explicit_member or value=="contains "+target:
                values.append(True)
            elif label in (_LEVEL|_LANGUAGE|_PRICE) and not _has(value,target):
                # Explicit categorical value distinct from requested category.
                values.append(False)
            # Generic list omission or prose is not proof of exclusion.
    if not values:return "unknown"
    # Different explicit categorical or numeric values are conflicting even
    # if both happen to satisfy an inequality; do not conceal disagreement.
    if len(set(values))>1 or len(set(compared))>1:return "conflict"
    matched=values[0]
    if c.strength=="exclude":matched=not matched
    return "satisfied" if matched else "violated"


def _quotes_assessment(quotes,name,c,label):
    claims=[]
    for quote in quotes:
        tail=_candidate_tail(quote,name)
        if not tail:continue
        if c.relation in ("at_most","at_least"):
            claims.extend(_numeric_claims(tail,label))
        else:
            claims.extend(_semantic_claims(tail,label))
    return _verdict(claims,c,label)


def _candidate_sentences(sources, name, other_names):
    # Catch omitted contradictory observations in the already approved text.
    # No additional source access. Multi-subject sentences fail closed as
    # attribution is ambiguous, rather than attributing another's value.
    result=[]
    for src in sources:
        for part in re.split(r"\r?\n+|(?<=[.!?])\s+",src):
            n=_norm(part)
            if _has(n,_norm(name)) and not any(_has(n,_norm(other)) for other in other_names):
                result.append(part)
    return result


def assess_constraints(subjects,cells,criteria,sources,constraints):
    rows=[]
    by_cell={(c.subject_id,c.criterion_id):c for c in cells}
    names=[s.name for s in subjects]
    for subject in subjects:
        all_claims=_candidate_sentences(sources,subject.name,[n for n in names if n!=subject.name])
        for constraint in constraints:
            cell=by_cell[subject.id,constraint.criterion_id]
            label=_norm(criteria[int(constraint.criterion_id.split()[-1])-1])
            if cell.status=="missing": verdict="unknown"
            elif cell.status=="conflict": verdict="conflict"
            else:
                cited=[q.quote for q in cell.evidence if not any(_has(_norm(q.quote),_norm(other))
                           for other in names if other!=subject.name)]
                used=_quotes_assessment(cited,subject.name,constraint,label)
                scanned=_quotes_assessment(all_claims,subject.name,constraint,label)
                if used=="conflict" or scanned=="conflict" or {used,scanned}=={"satisfied","violated"}:
                    verdict="conflict"
                elif "violated" in (used,scanned):verdict="violated"
                # Support requires both the actual cited evidence and the
                # independent scan of known subject-bound observations.
                elif used==scanned=="satisfied":verdict="satisfied"
                else:verdict="unknown"
            rows.append(ConstraintAssessment(subject.id,constraint,verdict))
    return tuple(rows)




def detect_literal_disagreements(subjects, criteria, sources, constrained_ids=()):
    """Find differing explicit label values on unique candidate-bound text.

    This catches omitted visible contradictions in unconstrained fields,
    while making no arbitrary semantic equivalence/entailment inference.
    Text claims with ambiguous attribution are left unverified.
    """
    disagreements=[]
    names=[s.name for s in subjects]
    for subject in subjects:
        for i,criterion in enumerate(criteria,1):
            cid=f"criterion {i}"
            if cid in constrained_ids:continue
            label=_norm(criterion)
            claims={}
            for source_id,text in sources:
                snippets=_candidate_sentences((text,),subject.name,[n for n in names if n!=subject.name])
                for snippet in snippets:
                    if not snippet.strip() or len(snippet)>500:continue
                    tail=_candidate_tail(snippet,subject.name)
                    values=list(_semantic_claims(tail,label))
                    # Exact numeric values with identical canonical units;
                    # unit conversion is not inferred.
                    numbers=_numeric_claims(tail,label)
                    values.extend(f"numeric:{n}:{unit}" for n,unit in numbers if n is not None)
                    # Numeric and textual extraction of the SAME observation
                    # must not become a fabricated disagreement. Prefer
                    # canonical numeric for bound-like fields except price.
                    if numbers:
                        if label in _PRICE:
                            numeric_values=["free" if n==0 else f"numeric:{n}:{unit}" for n,unit in numbers if n is not None]
                            values=numeric_values + [v for v in values if
                                (v=="free" and "free" not in numeric_values) or
                                (v=="paid" and all(x=="free" for x in numeric_values))]
                        else:
                            values=[f"numeric:{n}:{unit}" for n,unit in numbers if n is not None]
                    for value in values:
                        if value.startswith(("unknown","unclear","uncertain","not stated","not specified","unspecified","n/a","not available","unavailable")):
                            continue
                        claims.setdefault(value,(source_id,snippet.strip()))
            # Only different literal values represented by distinct exact
            # observations, or repeated distinct labels in a single snippet.
            if len(claims)>1:
                evidence=tuple(dict.fromkeys(claims.values()))
                if evidence:
                    disagreements.append(CriterionDisagreement(subject.id,cid,evidence[:4]))
    return tuple(disagreements)

"""Provider output shape, not authorization.

The documented Gemini JSON Schema subset guides syntactic shape only. Local
semantic decoder, capability checks, source/criteria validation, revision and
review gates remain authoritative. Locally computed candidate/selection/source
limits are deliberately not provider-owned response fields.
"""

def _object(properties, *, nullable=False):
    return {
        "type": ["object", "null"] if nullable else "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _string(description="", *, enum=None):
    out={"type":"string"}
    if description:out["description"]=description
    if enum is not None:out["enum"]=list(enum)
    return out


def _array(items,description=""):
    out={"type":"array","items":items}
    if description:out["description"]=description
    # Do not multiply the nested grammar state space with large maxItems;
    # every actual bound is independently enforced by the local decoder.
    return out


def semantic_response_schema(operations):
    """A fresh bounded response schema for the exact locally advertised operations.

    No native IDs, keys, paths, host details, figures or user text; no provider
    tools. An empty operation set cannot authorize anything.
    """
    def requirement():
        return _object({
            "criterion_id":_string("String ID of position in the same object's criteria array, 1-indexed.",
                                   enum=(f"criterion {n}" for n in range(1,9))),
            "strength":_string(enum=("hard","soft","exclude")),
            "relation":_string(enum=("equals","includes","at_most","at_least")),
            "value":_string("Exact reviewed predicate value."),
            "unit":_string("Explicit unit for numeric bounds; otherwise empty."),
        })

    step=_object({
        "kind":_string("An operation offered in the current local scope.",enum=operations or None),
        "argument":_string("Exact public query, supported visible target or explicit new filename; empty when specified by the operation."),
        "count":{"type":"integer","description":"Source visits only: 2 or 3 for a report, 0 for other operations."},
        "compare":{"type":"boolean","description":"True only for explicitly requested reading-source comparison in research_report."},
        "criteria":_array(_string(),"Ordered explicit criterion labels, at most eight, only for subject_report."),
        "requirements":_array(requirement(),"Every typed predicate references a criterion ID present in the same criteria array; otherwise empty."),
    })
    steps=_array(step,"Ordered exact supported steps; empty for clarify/unsupported. Never more than the locally offered sequence limit.")
    if not operations:steps["maxItems"]=0
    draft=_object({
        "topic":_string("Short public topic; retain exact prior topic unless explicitly corrected."),
        "constraints":_array(_string(),"Retained exact user qualifiers; do not omit unrelated prior constraints."),
        "criteria":_array(_string(),"Ordered explicit criterion labels, at most eight."),
        "output_requested":{"type":"boolean","description":"True only for an affirmative save or write request, or a retained explicit save objective."},
        "missing":_array(_string(enum=("topic","constraints","criteria","destination","filename","scope","clarification")),
                         "Unique unresolved information; empty for ready."),
        "base_revision":{"type":"integer","description":"Exact previous pending objective revision, 0 if no prior."},
        "mode":_string(enum=("start","refine","replace")),
        "requirements":_array(requirement(),"Typed reviewed predicates bound to this draft's ordered criteria; otherwise empty."),
    },nullable=True)
    return _object({
        "status":_string(enum=("ready","clarify","unsupported","needs_filename")),
        "goal":_string("Short restatement of the user's actual objective."),
        "steps":steps,
        "clarification":_string("Question or reason for clarify/unsupported; empty otherwise."),
        "draft":draft,
    })


def matches_semantic_schema(value,schema):
    """Independently check the exact small schema subset sent to the provider.

    Semantic correctness, current authority, size/format and intent checks
    remain separate. Unlike unconstrained legacy fixture input, the live
    provider response is required to match this exact shape before decoding.
    """
    kinds=schema.get("type")
    kinds=kinds if type(kinds) is list else [kinds]
    actual={dict:"object",list:"array",str:"string",int:"integer",bool:"boolean",type(None):"null"}.get(type(value))
    if actual not in kinds:return False
    if "enum" in schema and value not in schema["enum"]:return False
    if actual=="object":
        props=schema.get("properties",{})
        if not set(schema.get("required",()))<=set(value):return False
        if schema.get("additionalProperties") is False and set(value)-set(props):return False
        return all(matches_semantic_schema(item,props[name]) for name,item in value.items() if name in props)
    if actual=="array":
        if "maxItems" in schema and len(value)>schema["maxItems"]:return False
        return all(matches_semantic_schema(item,schema["items"]) for item in value)
    return True

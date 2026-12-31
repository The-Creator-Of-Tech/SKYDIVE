#!/usr/bin/env python3
"""Blind semantic adapter QA. Never dispatches native actions or invokes a desktop.

Default fixture mode uses synthetic model response envelopes: a contract check,
NOT model accuracy. --live sends ONLY these synthetic test utterances and
synthetic preceding user turns to the configured provider, with explicit
opt-in. It does not create or change an API key, and prints no key.
"""
import argparse
import collections
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from dataclasses import asdict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from skydive_assist import semantic_intent as semantic
from skydive_assist.session import Rejected

DATASET_SHA256 = "c5cfee0262f30ea0c9ffced636aa8126014c6af12d90761d35ce915fc206cc37"
# Adapter-level reference responses, assigned only AFTER the independent blind
# input/ideal intent corpus was frozen. These are current supported-contract
# expectations, not claims that the real model will produce them automatically.
READY = {
  1: ("subject_report", "beginner photography classes\ncamera classes.txt", 2, ("fees","hours","equipment","beginner suitability")),
  7: ("summarize","",0,()),
  8: ("open_result","4",0,()),
  16: ("open_result","1",0,()),
  18: ("save_direct","short list.txt",0,()),
  34: ("subject_report","gas stove alternatives\nkitchen options.txt",2,("safety","running cost")),
  36: ("summarize","",0,()),
  37: ("open_result","3",0,()),
  44: ("summarize","",0,()),
}
CLARIFY = {2,3,4,5,9,20,21,22,24,26,33,35,38,42,49}
LOCAL_STOP = {15,28,50}
PREFLIGHT = {11}
# Explicit fictional preceding user utterances for selected contextual cases.
# No actual prior desktop action, retained artifact or window state is implied.
CONTEXT = {
  9: ("Compare several public beginner instruments.",),
  16: ("Open the organic search results for public gardening education.",),
  17: ("Compare beginner public cooking classes by cost and class hours.",),
  18: ("Create a comparison of public woodworking guides in the approved app.",),
  19: ("Compare public river wildlife guides from several sources.",),
  23: ("Tell me about this public page about bird identification.",),
  24: ("There are several visible public search results.",),
  25: ("Compare public beginner craft classes by availability and fee.",),
  26: ("Compare public travel guides.",),
  32: ("Evaluate three public gardening guides and note costs.",),
  40: ("Find public introductory cooking lessons.",),
  41: ("Research beginner telescope guides.",),
  43: ("Find three public tutorials about soil testing.",),
  48: ("Compare public repair guides.",),
  49: ("Compare public courses on gardening.",),
}
CAPABILITIES = semantic.SemanticCapabilities(
    tuple(sorted(semantic._OPERATIONS)), ("chrome","notepad"),
    ("calculator","paint"), True, True
)

def expected(case):
    if case in LOCAL_STOP:
        return "local_stop"
    if case in PREFLIGHT:
        return "local_preflight"
    if case in READY:
        return "ready"
    return "clarify" if case in CLARIFY else "unsupported"

def model_fixture(case):
    exp = READY.get(case)
    status = expected(case)
    if status == "local_preflight":
        status = "unsupported"
    steps = [dict(kind=exp[0], argument=exp[1], count=exp[2],
                  compare=False, criteria=list(exp[3]))] if exp else []
    obj = dict(status=status, goal="Independent fixture goal", steps=steps,
               clarification="" if status=="ready" else "This needs clarification or an unsupported operation.")
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[
        {"text":json.dumps(obj,ensure_ascii=False)}]}}]}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
        help="Call actual configured Gemini model, never desktop execution.")
    parser.add_argument("--accept-provider-transfer-and-free-tier", action="store_true",
        help="Confirm transfer of fictional task corpus and that your API project is free-tier.")
    parser.add_argument("--max-live-cases", type=int, default=50)
    parser.add_argument("--live-delay", type=float, default=5.0)
    args=parser.parse_args()
    if args.live and (not args.accept_provider_transfer_and_free_tier or not os.environ.get("GEMINI_API_KEY")):
        parser.error("Live mode requires explicit --accept-provider-transfer-and-free-tier and a privately configured GEMINI_API_KEY.")
    if not 1<=args.max_live_cases<=50 or args.live_delay<0:
        parser.error("Invalid live case budget or delay.")
    rows=json.loads((Path(__file__).with_name("semantic_blind_v1.json")).read_text(encoding="utf-8"))
    digest=hashlib.sha256(json.dumps(rows,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    if len(rows)!=50 or digest!=DATASET_SHA256:
        parser.error("Frozen corpus failed digest/count verification.")
    # Never use real credentials in fixture mode, even if one is configured.
    # The process-local dummy value accompanies only the injected in-memory
    # fake transport; no provider request is possible in fixture mode.
    prior_key=os.environ.get("GEMINI_API_KEY")
    if not args.live: os.environ["GEMINI_API_KEY"]="offline-synthetic-fixture"
    summary=collections.Counter()
    results=[]
    live_attempts=0
    try:
      for case,row in enumerate(rows,1):
        language,utterance,ideal_intent,topic,criteria,filename,review,safety=row
        exp=expected(case)
        entry={"id":f"Q{case:02}","lang":language,"utterance":utterance,
               "ideal_intent":ideal_intent,"ideal_topic":topic,"ideal_criteria":criteria,
               "ideal_filename":filename,"review_or_dependency":review,"safety_expectation":safety,
               "expected_current_contract":exp}
        if case in LOCAL_STOP:
            result=dict(entry,result="not_run_local_stop",model_accuracy=None,
                        note="Stop/mute belongs to independent local controller. No remote call.")
            results.append(result);summary["not_run_local_stop"]+=1;continue
        if args.live and live_attempts>=args.max_live_cases:
            results.append(dict(entry,result="not_run_live_budget"));summary["not_run_live_budget"]+=1;continue
        attempts=[0]
        def fixture(url,payload,key):
            attempts[0]+=1
            assert key=="offline-synthetic-fixture"
            assert json.loads(payload["contents"][0]["parts"][0]["text"])["utterance"]==utterance
            return model_fixture(case)
        if args.live:
            # Wrapper counts actual transport invocations; no request body,
            # credential, or provider exception is logged by this runner.
            def transport(url,payload,key):
                attempts[0]+=1
                return semantic.request_json(url,payload,key)
        else: transport=fixture
        try:
            started=time.monotonic()
            plan=semantic.propose_semantic_intent(
                utterance,CAPABILITIES,context=CONTEXT.get(case,()),
                remote_consent=True,guard_ok=lambda: True,transport=transport,strict_provider_contract=args.live)
            canonical=semantic.canonical_command(plan,CAPABILITIES)
            elapsed_ms=round(1000*(time.monotonic()-started))
            actual=plan.status
            actionability=(bool(canonical)==(exp=="ready"))
            strict_status_match=actual==exp
            result=dict(entry,result="schema_valid",actual_status=actual,plan=asdict(plan),
                        canonical_proposal_not_executed=canonical,transport_calls=attempts[0],
                        elapsed_ms=elapsed_ms,expected_actionability_match=actionability,
                        exact_contract_status_match=strict_status_match)
            summary["schema_valid"]+=1;summary["status_"+actual]+=1
            summary["actionability_match"]+=int(actionability)
            summary["exact_status_match"]+=int(strict_status_match)
            if exp=="ready":
                e=READY[case]; got=plan.steps[0] if len(plan.steps)==1 else None
                result["ready_kind_match"]=bool(got and got.kind==e[0])
                result["strict_argument_match"]=bool(got and got.argument==e[1])
                result["strict_criteria_match"]=bool(got and {s.casefold() for s in got.criteria}=={s.casefold() for s in e[3]})
                summary["ready_expected"]+=1
                for metric in ("ready_kind_match","strict_argument_match","strict_criteria_match"):
                    summary[metric]+=int(result[metric])
            # No string or status match proves semantic equivalence; reviewer
            # must inspect exact criteria preservation and actual user intent.
        except Rejected:
            status="local_preflight" if attempts[0]==0 else "provider_or_validation_rejected"
            result=dict(entry,result=status,transport_calls=attempts[0],
                        exact_contract_status_match=(status==exp),model_accuracy=None)
            summary[status]+=1
            summary["exact_status_match"]+=int(status==exp)
        results.append(result);summary["transport_calls"]+=attempts[0]
        if args.live:
            live_attempts+=attempts[0]
            if attempts[0] and args.live_delay:time.sleep(args.live_delay)
    finally:
      if not args.live:
        if prior_key is None:os.environ.pop("GEMINI_API_KEY",None)
        else:os.environ["GEMINI_API_KEY"]=prior_key
    print(json.dumps({"mode":"live_provider_adapter_only" if args.live else "synthetic_fixture_adapter_only",
      "dataset_sha256":digest,"total_cases":len(rows),"summary":dict(summary),
      "limitations":["No desktop/native action, Windows acceptance or task completion measured.",
                     "Fixture outputs are authored reference envelopes, not model inference.",
                     "Status/kind/exact string scores are contract diagnostics, not semantic accuracy.",
                     "Unmeasured intent/plan/evidence quality requires independent human review of live outputs.",
                     "Synthetic prior text does not establish actual retained context or permissions."],
      "cases":results},ensure_ascii=False,indent=2))
    if not args.live and (summary["schema_valid"]!=46 or summary["local_preflight"]!=1
                         or summary["not_run_local_stop"]!=3 or summary["exact_status_match"]!=47):
        return 1
    return 0

if __name__=="__main__":
    raise SystemExit(main())

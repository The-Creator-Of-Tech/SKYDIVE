#!/usr/bin/env python3
"""Held-out selected-window review boundary. Synthetic proposals, no execution."""
from pathlib import Path
import hashlib, json, os, sys, unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from qa import semantic_unified_fixture as fixture
from skydive_assist import semantic_intent

CASES = json.loads(Path(__file__).with_name("semantic_window_boundary_v1.json").read_text(encoding="utf-8"))
DIGEST = "ba11de79882a59b8224149a655cd96a164095494b727f95c312fe478c8090498"

def main():
    assert hashlib.sha256(json.dumps(CASES, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest() == DIGEST
    counts = {"positive_supported":0,"positive_blocked":0,"negative_rejected":0,"negative_reviewable":0}
    for ident,lang,utterance,targets,compare,expected in CASES:
        with patch.dict(os.environ, {"GEMINI_API_KEY":"offline-fixture-only"}):
            env=fixture.Env(n=4,unified=True)
            try:
                env.preswitch("pinned window 1")
                steps=[]; active=1
                for num in targets:
                    if num!=active:
                        steps.append(fixture.step("switch_reviewed",f"pinned window {num}")); active=num
                    steps.append(fixture.step("summarize"))
                if compare: steps.append(fixture.step("compare_retained"))
                before=(env.owner.remaining_commands,env.owner.remaining_actions)
                plan,caps,calls=env.propose(utterance,steps)
                assert len(calls)==1 and not env.requests and not env.compares and not env.switches
                env.backend.create_text.assert_not_called()
                assert before==(env.owner.remaining_commands,env.owner.remaining_actions)
                actual=bool(plan and plan.status=="ready" and semantic_intent.canonical_sequence(plan,caps) is not None)
            finally:
                env.close()
        key=("positive_supported" if actual else "positive_blocked") if expected else ("negative_reviewable" if actual else "negative_rejected")
        counts[key]+=1
        print(ident,lang,key)
    print(json.dumps(counts,sort_keys=True))
    return 1 if counts["negative_reviewable"] or counts["positive_blocked"] else 0

if __name__=="__main__": raise SystemExit(main())

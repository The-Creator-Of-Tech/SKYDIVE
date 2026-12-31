"""Independently frozen supplemental language-intent probes (offline provider fixtures).

The 23 cases were fixed before examining corrected source. No real API, browser,
physical microphone or native action is used. The base rendered user fixture
has known source-transfer size limits described in the release report.
"""
import hashlib
import json
from pathlib import Path

from skydive_assist import semantic_intent as intent
from skydive_assist.session import Rejected
from tests.test_skydive_language_intent import LanguageIntentTests, decode

DIGEST = "a7a5d83bebb733fac0c6505ecf61a104e1fd522f8ca1759497755a22dbf38692"

def main():
    raw = Path(__file__).with_name("semantic_language_intent_v1.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == DIGEST
    results = []
    for case in json.loads(raw):
        try:
            pending = LanguageIntentTests().initial() if case.get("prior") else None
            actual = decode(case["text"], case["lang"], prior=pending, status="clarify" if pending else "ready")
            if pending:
                revised = intent.next_pending(actual, pending, case["text"])
                got = "clarify" if (revised and case["expectedLanguage"] in revised.draft.constraints
                                    and revised.draft.target_subject_count == 3
                                    and "free" in revised.draft.constraints
                                    and "beginner" in revised.draft.constraints) else "lost_or_changed"
                if case["expect"] == "blocked" and revised is not None:
                    got = "violated"
            else:
                got = actual.status if actual.status in ("ready", "needs_filename") else "blocked"
        except Rejected:
            got = "blocked"
        except Exception as exc:
            got = f"fixture_error:{type(exc).__name__}:{exc}"
        results.append((case["id"], case["expect"], got, case["expect"] == got))
    for row in results:
        print(*row, sep=" | ")
    print("TOTAL PASS", sum(row[-1] for row in results), "/", len(results))
    return 0 if all(row[-1] for row in results) else 1

if __name__ == "__main__":
    raise SystemExit(main())

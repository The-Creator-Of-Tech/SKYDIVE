"""Explicit product/historical suite selection. Full discovery remains available.

Historical native fixture tests are not shipped user workflows. They retain
their own CI job and actual failures; they are never counted as product passes
or silently marked skipped.
"""
import sys
import unittest
from pathlib import Path

LEGACY_CLASSES={
    ("test_native","NativeTests"),
    ("test_guide_overlay","NativeGuideTests"),
    ("test_guide_overlay","PlacementTests"),
    ("test_classic_notepad","NativeClassicNotepadTests"),
    ("test_classic_notepad","ClassicNotepadBoundaryTests"),
    ("test_read_only_window","NativeReadOnlyWindowTests"),
    ("test_document_workflow","NativeDocumentWorkflowTests"),
    ("test_console_queue","ConsoleQueueTests"),
    ("test_console_queue","LiveUIBoundaryTests"),
}

def cases(suite):
    for test in suite:
        if isinstance(test,unittest.TestSuite):
            yield from cases(test)
        else:
            yield test

def is_legacy(test):
    return (type(test).__module__.split(".")[-1],type(test).__name__) in LEGACY_CLASSES

def main():
    if len(sys.argv)!=2 or sys.argv[1] not in {"active","legacy","all"}:
        print("Usage: python -m tests.suite active|legacy|all",file=sys.stderr)
        return 2
    mode=sys.argv[1]
    folder=Path(__file__).resolve().parent
    all_cases=list(cases(unittest.defaultTestLoader.discover(str(folder))))
    selected=[case for case in all_cases if mode=="all" or is_legacy(case)==(mode=="legacy")]
    if not selected:
        raise RuntimeError("Selected test suite is empty.")
    print(f"Suite {mode}: {len(selected)} selected of {len(all_cases)}; "
          f"{sum(is_legacy(c) for c in all_cases)} historical fixture cases separately classified.",flush=True)
    return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(selected)).wasSuccessful() else 1

if __name__=="__main__":
    sys.exit(main())

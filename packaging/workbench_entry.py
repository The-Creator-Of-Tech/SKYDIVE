"""Entrypoint bundled by PyInstaller, with a documented offline self-test."""
import sys
from skydive_assist.desktop_app import main

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        from skydive_assist.desktop_package_selftest import run_selftest
        sys.exit(run_selftest(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test-wake":
        from skydive_assist.offline_wake_selftest import run_wake_selftest
        sys.exit(run_wake_selftest(sys.argv[2]))
    if len(sys.argv) == 2 and sys.argv[1] == "--controls":
        main(controls=True)
    elif len(sys.argv) == 1:
        main()
    else:
        sys.exit(2)

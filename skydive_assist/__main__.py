"""Active real-desktop entry point; retired practice console is test-only."""
import sys
from .desktop_app import main

if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--controls":
        main(controls=True)
    elif len(sys.argv) == 1:
        main()
    else:
        sys.exit(2)

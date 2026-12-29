"""Console-bootloader child; the parent suppresses only its unused console."""
import sys
from skydive_assist.fixture import main

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(2)
    main(sys.argv[1])

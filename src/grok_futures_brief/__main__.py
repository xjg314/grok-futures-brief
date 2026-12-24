"""Allow python -m grok_futures_brief."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())

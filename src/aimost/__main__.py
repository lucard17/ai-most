import os
import sys

if os.name == "nt" and not sys.flags.utf8_mode:
    # started without the launcher (``python -m aimost``): a pipe on Windows carries the code page, Claude Code reads UTF-8
    os.environ["PYTHONUTF8"] = "1"   # and so do the programs it starts
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

from .cli import main

sys.exit(main())

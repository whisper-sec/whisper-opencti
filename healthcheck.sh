#!/bin/sh
# Liveness check for the whisper-opencti connector. Returns 0 when the
# python entrypoint (`python -m src.main`, or `src.feed_main` for the brand
# feed import) is alive, 1 otherwise.
#
# The connector has no HTTP listener, so a process-existence check is the
# simplest meaningful liveness signal. The `[p]ython` character-class trick
# prevents grep from matching its own argv when scanned by `ps`.
ps | grep -q '[p]ython -m src\.' || exit 1
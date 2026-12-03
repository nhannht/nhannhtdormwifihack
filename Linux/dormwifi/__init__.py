"""Signs in to a captive-portal WiFi and keeps the session alive.

A Linux port of the macOS app in this repository: the same three step MikroTik
CHAP sign-in, the same session watcher, and a GTK 4 window in place of the menu
bar icon. Standard library plus PyGObject, nothing else.
"""

from __future__ import annotations

#: Bumped with every release, and always together with ``__released__`` below.
#: The two are one fact: a number without a date cannot be told apart from the
#: build before it when both are called "1.1".
__version__ = "1.1.1"

#: The day this version went out. A released build carries the date it was
#: released, never today's date, so the same file read a month later still says
#: which release it is.
__released__ = "2026-12-03"


def release_label() -> str:
    """The version and its release date as one string.

    Every surface that shows a release uses this — the window, the tray menu,
    ``--version``, ``status``, and the log's session banner — so they cannot
    disagree. The banner is the one that matters most: when a long-running
    window is still executing the code it loaded hours ago, the version in its
    banner is what says so, and the fix is a restart rather than a rebuild.
    """
    return f"{__version__} (released {__released__})"


__all__ = ["__released__", "__version__", "release_label"]

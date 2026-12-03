"""Which build is this, and when did it go out.

The question these tests protect is the one that cost an afternoon: a window
left running keeps executing the modules it loaded at startup, so after an
update the only thing that says "you are still on the old code" is a version
the surfaces agree on and a release date that cannot drift.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import unittest

from dormwifi import __released__, __version__, release_label


class ReleaseLabelTests(unittest.TestCase):
    def test_the_label_carries_both_the_number_and_the_day(self):
        self.assertEqual(release_label(), f"{__version__} (released {__released__})")

    def test_the_version_is_three_numbers(self):
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")

    def test_the_release_date_is_a_real_iso_date(self):
        # A typo here would ship a build that cannot be placed in time.
        parsed = dt.date.fromisoformat(__released__)
        self.assertEqual(parsed.isoformat(), __released__)

    def test_every_surface_says_the_same_thing(self):
        # The window, the tray, `--version`, `status` and the log banner all read
        # this one function; a second copy of the string anywhere is how they
        # start disagreeing.
        from dormwifi import cli, tray

        entries = tray.menu_entries(_status(), running=True)
        version_entries = [entry for entry in entries if release_label() in entry.label]
        self.assertEqual(len(version_entries), 1)
        self.assertFalse(version_entries[0].enabled)

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), self.assertRaises(SystemExit):
            cli.parse(["--version"])
        self.assertIn(release_label(), buffer.getvalue())


def _status():
    from dormwifi.status_board import WatcherStatus

    return WatcherStatus()


if __name__ == "__main__":
    unittest.main()

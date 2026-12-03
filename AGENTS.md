# nhannhtdormwifihack

Signs in to a captive-portal WiFi and keeps the session alive: a MikroTik CHAP
sign-in, a watcher that renews at the session boundary, and a safety net that
falls back to another network when the internet stays down.

```
Sources/nhannhtdormwifihackKit/    the Swift engine (macOS and iOS)
Sources/nhannhtdormwifihackCLI/    the Swift command line tool
Sources/nhannhtdormwifihackMenuBar/ the macOS menu bar app
iOS/                               the phone app and its tunnel
Tests/                             the Swift tests
Linux/                             the Linux port: Python, GTK 4 window, tray icon
Android/                           the Android port: Java, foreground service, one screen
```

`Linux/` and `Android/` each have their own `README.md`, and both read the same
settings keys — `~/.config/nhannhtdormwifihack/settings.json` for the first, the
app's preferences for the second. Checks: `swift test` for the Swift side,
`cd Linux && python3 -m unittest discover -s tests -t .` for the Python port,
`cd Android && ./check.sh` for the Java one.

## The hotspots this exists for

Verified on `INET - Free WiFi` / `WIFI INET 5G`, 2026-11-06, and again on
2026-12-03 after the splash page changed. Re-verify before trusting any of it;
the portal is a third party's.

- Router: MikroTik at `192.168.200.1` (a second address, `10.11.0.1`, answers for
  the portal's hostname while the client is captive).
- Portal: **Awing Connect at `http://v1.awingconnect.vn`**. Since 2026-12-03 the
  splash page is a `<meta http-equiv="refresh">` stub with an empty body: its URL
  carries `serial`, `client_mac`, `client_ip`, `userurl`, `login_url` and — under
  the underscore spelling, octal-escaped — `chap_id` and `chap_challenge`. There
  is no form and no `chap-id` input, so `portal_fallback_url` is no longer needed
  on this network. `/status` now answers `302 /login` instead of a session page.
- The portal hashes the password itself. Its login form carries
  `username=inet_15m-15m` and a `password` that is already
  `MD5(id + password + challenge)`, with no chap fields on the form and nothing
  in its JavaScript that hashes anything — it gets the challenge from its own
  URL. Posting that value as-is is what a browser does; hashing it again is
  rejected as "invalid password".
- The portal issues a free 15-minute account (`inet_15m-15m`); there is no
  username or password on this network.
- `/login` stops answering entirely while a session is open. `/status` is the only
  endpoint safe to ask first, and `/logout` hangs too — never call it to end a
  session for testing. Wait for the lapse instead.
- While captive, plain HTTP to the portal host passes through the walled garden;
  HTTPS to it is reset in curl and in Chromium alike (`ERR_CONNECTION_CLOSED`).

## Do not repeat

- **Judging the splash page by one HTML shape** — on 2026-12-03 the router
  replaced its CHAP login form with a meta-refresh stub and every sign-in failed
  as "not a hotspot login page" for two hours, because the detector looked for
  `chap-id`/`username` in the body. A page is a login page if it carries the
  challenge *anywhere*: inputs, a redirect URL, either spelling. Capture the page
  before believing a theory about why it stopped matching.

- **Diagnosing a captive portal from the pages** — don't build a theory from HTML
  the router serves. Record one real sign-in (`sudo Linux/tools/capture-login.sh`)
  and read the requests in the pcap. Five wrong hypotheses (portal API, account,
  click-through form, WISPr, wrapped `dst` chain) each cost an hour; one capture
  answered it.
- **Assuming a credential model** — a free hotspot has no login, and the account
  its status page displays belongs to the *previous* session. Check whether the
  portal issues accounts before adding username/password anywhere.
- **Testing on the live network without a rollback** — any script that changes
  the connection restores it in a trap, re-enables autoconnect, and verifies a
  204 from a connectivity check afterwards. Never leave `autoconnect-priority`
  changed: a network with no internet then wins over a working one.
- **`pgrep -f <text>` followed by a kill** — the pattern matches the shell running
  it. List with `pgrep -f "[t]ext"` and kill those PIDs.
- **Bounding an interactive capture with `timeout`** — it swallows ^C, so the
  person recording cannot stop it. `exec` the capture tool instead.
- **Wiring an installed command** — test it through the installed symlink, not
  through the checkout path. `~/.local/bin/<name>` makes `dirname $0` resolve to
  `~/.local`, so a script that derives its package directory from `$0` fails with
  "No module named …" while the checkout is fine; follow the link first.
- **Desktop entries** — run `desktop-file-validate` (an unregistered category
  hides the entry), and make `StartupWMClass` match the window's real WM_CLASS
  from `xprop`: for `python3 -m package` that is `__main__.py` until
  `GLib.set_prgname` is called, and a mismatch puts two icons in the dock.
- **Calling a sign-in fixed** — the evidence is `Logged in.` in the log *and* a
  204 from the connectivity check, in the same run. A session someone else opened
  proves nothing.

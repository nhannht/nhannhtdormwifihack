# Dorm WiFi on Linux

The macOS app in this repository, ported: the same three step MikroTik sign-in,
the same watcher that signs back in the moment a session lapses, and a GTK 4
window in place of the menu bar icon.

Python with the standard library, plus PyGObject for the window. No virtualenv,
no `pip install`, nothing to build.

## Install

```bash
sudo apt install python3-gi gir1.2-gtk-4.0
```

Those are the only outside dependencies. `gir1.2-gtk-4.0` pulls in the GTK 4
runtime, and `python3-gi` is PyGObject. The command line tool works without
them; only the window needs them.

Then, from this directory:

```bash
./bin/dormwifi --help
```

Nothing is installed into the system. `bin/dormwifi` puts this checkout on the
path and runs `python3 -m dormwifi`, so an edit is live the next time you run it.
To put it on your `PATH`:

```bash
ln -s "$PWD/bin/dormwifi" ~/.local/bin/dormwifi
```

For a launcher in the application grid, with the icon and a `dormwifi` command
on the `PATH`:

```bash
./tools/install-launcher.sh              # application grid
./tools/install-launcher.sh --desktop    # ... and a shortcut on the Desktop
./tools/install-launcher.sh --uninstall  # take all of it back out
```

No root, nothing outside your home directory, safe to run twice. It writes an
entry whose `Exec` is the absolute path of this checkout, so **moving the
checkout means running it again**. After that, Super and "Dorm WiFi" opens the
window, and the same entry sits on the Desktop if you asked for one.

## What it does on Linux

| | macOS build | this one |
|---|---|---|
| Router address | `sysctl` routing table | `/proc/net/route`, then the first address of the local subnet |
| Which network we are on | `networksetup` | `nmcli` |
| Rejoin a network | `networksetup -setairportnetwork` | `nmcli connection up id` |
| Start at login | launchd agent | systemd user unit |
| The UI | menu bar icon and a drop-down | one GTK 4 window |
| One watcher at a time | `flock` on a file | `flock` on the same kind of file |

Everything else is a straight port: the three step sign-in, the CHAP hashing,
the status page reader, the safety net with its backoff, the run lock, the log.

**Rejoining needs NetworkManager.** A network this machine has never saved cannot
be joined from here, because joining needs its password and this runs without
anyone watching. That is the same limit the macOS build has with
`networksetup`: join the hotspot and the fallback network by hand once, with
"Automatically connect" ticked, and they can be rejoined from then on.

**The icon in the top bar is real, and not drawn by GTK.** GTK 4 removed
`Gtk.StatusIcon`, and libayatana-appindicator — what most tray libraries use on
Linux — is a GTK 3 library, which a GTK 4 process cannot load. Neither is the
obstacle it looks like: a tray icon is a D-Bus conversation. This exports
`org.kde.StatusNotifierItem` and a `com.canonical.dbusmenu` menu, and whichever
shell runs `org.kde.StatusNotifierWatcher` draws them — GNOME with the
AppIndicator extension, KDE, Xfce, Cinnamon, Budgie. That is what
libayatana-appindicator does internally.

The shape of the icon says what the colour says, so it still means something in
a monochrome or recoloured panel: a filled circle signed in, a ring while it is
working, a triangle when the router is not there, a rounded pair of dots on the
safety-net network, two bars when paused. Hovering shows the headline and the
countdown; the menu has the same rows the macOS menu has, plus a live countdown
in its first line.

Closing the window hides it and leaves the watcher running, with a notification
to say so; **Quit is in the icon's menu**. On a desktop with no tray host the
window is the whole UI, and closing it quits, because otherwise there would be no
way back to it.

## The window

```bash
./bin/dormwifi gui
./bin/dormwifi run --menu     # same window, and follow its log here
```

- the state at the top, with the countdown moving as you read it
- which network, which router, whether the internet is actually up
- **Pause** / **Start**, **Sign in now**, **Log out**
- **Hotspot network**: the networks NetworkManager has saved, so you point it at
  a renamed hotspot by picking it rather than typing it
- the log, with the previous runs in it, and a button that opens the file
- the **Version** row: the build this window is running, and the day it was
  released

If a systemd service or a terminal already holds the watcher, the window notices
and becomes a viewer: it reads the status file and tails the log instead of
competing for the lock. Two watchers both post to `/login` the moment a session
lapses, and the router rejects the second one.

## The command line

Same engine, more knobs, and no GTK needed.

```bash
dormwifi              # sign in, then keep the session alive
dormwifi run          # the same thing
dormwifi login        # sign in once and exit
dormwifi status       # am I signed in? is the internet up?
dormwifi discover     # read the router's login page and look for the portal's address
dormwifi logout       # end the session
dormwifi install      # start at login, restart if it dies
dormwifi uninstall    # stop doing that
dormwifi config path  # where the settings file is
dormwifi config show  # what is in it
dormwifi config set interval 20
dormwifi --version    # dormwifi 1.1.1 (released 2026-12-03)
```

`status` opens with the same version line, the tray menu names the build just
above **Quit**, and every session in the log starts with a banner carrying it:

```text
--- session started at 2026-12-03 10:50:59 · Dorm WiFi 1.1.1 (released 2026-12-03) ---
```

That banner is there for one reason: a window left running keeps executing the
modules it loaded at startup. After an update the running build and the file on
disk differ, and the version in the banner is what says so — the answer is to
quit and reopen the window, not to rebuild anything.

`install` writes `~/.config/systemd/user/nhannhtdormwifihack.service` and enables
it. Reinstall with `--verbose` to have the service log every step rather than
only warnings and failures.

## Settings

The file is `~/.config/nhannhtdormwifihack/settings.json` (or under
`$XDG_CONFIG_HOME`). The keys are the same as the macOS and Windows builds, so a
file from either loads unchanged, and keys this build does not recognise are
carried through when it saves.

```bash
dormwifi config set wifi_name "INET - Free WiFi"
dormwifi config set fallback_wifi_name "my phone"
```

| Key | What it is | Default |
|---|---|---|
| `wifi_name` | The network to stay on | empty |
| `fallback_wifi_name` | The safety net network. Empty turns the net off | empty |
| `username` | An account to sign in with, straight at the router | empty |
| `password` | Its password. Set both and the portal is never contacted | empty |
| `gateway_ip` | The router. Empty means ask this machine | empty |
| `interval` | How many minutes a session lasts | `15` |
| `check_interval_secs` | How often to look at the connection | `2` |
| `portal_fallback_url` | Portal address, for when the router names none | empty |
| `destination_url` | Where the router sends you after sign-in | Apple's check page |
| `logout_url` | An explicit logout address, if there is one | empty |
| `auto_connect` | Rejoin `wifi_name` when the router goes quiet | `true` |
| `check_wifi_every_time` | Check the network every pass, not just once | `false` |

### This hotspot: Awing Connect

Worth writing down, because none of it is deducible from the pages involved.

The dorm network (`INET - Free WiFi`, `WIFI INET 5G`) runs the **Awing Connect**
captive portal. The router at `192.168.200.1` serves a splash page whose only job
is to make the browser load a URL it builds in JavaScript:

```
http://v1.awingconnect.vn/login?serial=…&client_mac=…&client_ip=…
      &userurl=…&login_url=http://192.168.200.1/login
      &chap_id=\063&chap_challenge=\150\321…
```

That page is the portal, it is reachable over plain HTTP while captive (the
walled garden allows exactly that host), and its JavaScript calls, in order:

```
POST /Home/VerifyUrl   GET /  POST /Content/GetCustomer
POST /Content/GetCampaignHtml   POST /Analytic/Send
```

Those are the four endpoints this app already speaks, so it needs no code for
this network — only one setting:

```bash
dormwifi config set portal_fallback_url "http://v1.awingconnect.vn"
```

The router's splash names no portal, so `discover` cannot find it: the address
is built by JavaScript at run time. If the hostname ever changes, the way to
recover it is to record one sign-in and read the requests — see below.

### When the sign-in is a button in a browser popup

Some hotspots authorize you by having a browser press a button. The request that
button sends is the entire protocol, and the page carrying it is served only to a
client the router already considers captive — so it cannot be fetched from
outside, and the splash page the router does serve is a stub with no button in it.

To make that one replayable, record it once while signing in by hand:

```bash
sudo Linux/tools/capture-login.sh      # then sign in through the popup, then Ctrl-C
```

That writes a pcap of the plain-HTTP login to `/tmp/dormwifi-login.pcap`. The
request inside it is what the app has to send every fifteen minutes.

### When there is no portal to ask

Some hotspots do not hand out accounts. They serve a splash page with a CHAP
challenge and nothing else — no form action, no advert API — and while the client
is captive the router intercepts every plain request and resets TLS to any portal
host, so an account cannot be fetched from the captive side at all. On those,
`username` and `password` in the settings file are the whole story: the app reads
the challenge from the router, hashes the password against it, and posts. No
page, no popup, nothing to approve, every fifteen minutes forever.

```bash
dormwifi config set username "your account"
dormwifi config set password "your password"     # not echoed
```

`dormwifi config show` will print the password; the file is mode 0600.

**Do not set `gateway_ip`.** Leaving it empty means "ask this machine which
router it is using right now", and that is almost always what you want.

### When this machine enforces its own DNS

A VPN can put every lookup through a resolver it reaches — Tailscale with the
DNS feature on does exactly that — and the machine then stops asking the router
anything. That is invisible until the session lapses: the VPN's path is outside
the walled garden, so lookups stall, and the one lookup the sign-in cannot skip
is the portal's name. The sign-in therefore asks the router's DNS first for that
host and connects to whatever address it gives, keeping the name in the request.
Nothing has to be turned off, and on a healthy link the router just forwards and
the answer is the same one the system would have given.

The browser popup is a separate matter and not something this can fix:
NetworkManager resolves its own connectivity check, so with the VPN's resolver
unreachable it reports "no internet" instead of "captive portal". The watcher
renews the session anyway; to reach the portal in a browser, open the router by
address — `http://192.168.200.1/login` — which needs no DNS at all.

The log, the status file the window reads and the run lock live in the same
directory:

```
~/.config/nhannhtdormwifihack/
  settings.json     the settings, mode 0600 because it can hold an API key
  activity.log      capped at 512 KiB, trimmed at a line boundary
  status.json       what the watcher is doing, for a window in another process
  watcher.lock      held by the one running watcher
  service.err.log   standard error of the systemd unit, if installed
```

## Tests

```bash
cd Linux && python3 -m unittest discover -s tests -t .
```

The suite runs with no network and no hotspot needed: the CHAP hashing against
the same golden value the Swift tests use, the HTML field scraper, the status page
reader, the order the login steps go out in against a scripted router, the DNS
reply reader and the resolver that asks the router first, the settings file round
trip, the log, the run lock, the route arithmetic, and the window's wiring. The
window tests build the real window unmapped and read the labels back, and they
skip themselves when there is no display.

## Releasing

The version and its release date live in one place, `dormwifi/__init__.py`, and
are bumped together:

```python
__version__ = "1.1.1"
__released__ = "2026-12-03"
```

Every surface reads `release_label()` — the window's **Version** row, the tray
menu, `--version`, `status`, and the session banner in the log — so there is no
second copy of the string to forget. A released build carries the day it went
out, never today's date, or the same file read a month later would claim to be
newer than it is.

## Licence

Apache 2.0, the same as the rest of this repository. See `../LICENSE`.

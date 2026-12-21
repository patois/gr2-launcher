GR-2 launcher
==============

Unofficial software — not supported by Tasty Chips

This software is an independent community project. It is not affiliated with,
endorsed by, or supported by Tasty Chips. For installation help, bug reports,
and support, please contact this project’s maintainers rather than Tasty Chips.
Use it at your own risk.

License
-------
Original launcher material is covered by the GR-2 Launcher Careware
Source-Available License 1.0. Copyright (c) 2026 sdkboi. If the launcher
helps you, please consider supporting a charity or doing someone a kindness.
This request is voluntary.

Paid performances and commercial recordings are allowed. Selling the
software, charging for access or bundling it with a paid product requires
separate written permission. Redistribution requires matching source under
the same terms. See LICENSE for full conditions, including public source
availability and network use. The encoder_response.py and panel_input.py
modules retain their MIT license. Independent apps keep their own licenses.

To export matching source from the same checkout as your build, run
  python3 tools/export-source.py dist/gr2-launcher-source.tar.gz

Host requirements for building
------------------------------

- Linux or macOS with Python 3.11+ and its standard library; a writable checkout
  and output directory. Packaging is independent of host CPU architecture,
  so an ARM64 compiler or cross compiler is not required.

- Bash and normal Unix process/file utilities for subprocess tests. Run
  python3 build.py to test and package. No pip dependencies, root access,
  Docker or firmware archive are needed to create the launcher bundle.

- System SDL2 is needed for desktop previews and SDL integration tests;
  headless previews can use SDL_VIDEODRIVER=dummy. Linux ALSA integration
  checks additionally need libasound and aplay (alsa-utils). Platform-specific
  checks may be skipped on other hosts; packaging alone does not test hardware.

- The target's ARM64 Linux, KMSDRM, panel and uinput requirements below
  apply when running on the instrument, rather than when packaging on a host.

Independent graphical launcher; the firmware patcher remains the separate
gr2-firmware-patcher project. No sibling checkout is needed at runtime.

Boot -> menu -> selected app -> menu after normal Quit.
Choosing Original Synth, a failed app, launcher failure or held SHIFT + PLAY + PRESET
emergency gesture ends the custom session and returns to vendor runrs. A normal
zero exit reopens the menu with no countdown. The patched firmware stays installed.

Runtime: Linux ARM64, Python 3.11 (standard library only), system SDL2 with
KMSDRM, root access to panel GPIO/SPI and /dev/uinput. Hardware access adapts
PanelSPI and bit assignments from the local ScummVM hardware reference.
There is no firmware version/hash allowlist.

Installation
-------------
Build: python3 build.py
This runs tests and verifies the standalone dist/gr2-launcher.tar bundle.
Extract under /media/internal, producing /media/internal/gr2-launcher/launch.sh,
or under a mounted USB drive as <mount>/gr2-launcher/launch.sh.
Keep the top-level gr2-launcher directory name. Save an existing config.json
before replacing an installation. SHA256SUMS.json audits bundle files.
The firmware hook chooses USB before internal and supplies the boot protocol.
No OS package installation, firmware write or overlay remount is performed.

Add applications under /media/internal/apps/<app>/gr2-app.json, or
<mounted-usb>/apps/<app>/gr2-app.json. Read APP_FORMAT.txt for the schema,
compatible foreground commands and input mappings.
The menu refreshes every 2 seconds; USB wins for duplicate app ids.

Navigate with OP, select with OP push/PLAY, or touch a card then START.
Tap the star on any app card to toggle its favourite status without launching
it. Favourites have a filled amber star and appear before other apps; an
outline star marks other apps. Original Synth stays above the app list.

Tap ARRANGE to move cards. Drop a card onto another card to take that card's
position; the target slot is highlighted in amber. Hold the card at either
screen edge or over PREV/NEXT for 0.7 seconds to change pages, then drop onto
the desired card. Moves stay within the favourites group or the other-apps
group. CONFIRM saves the previewed order and star changes together; CANCEL
(or desktop Escape) discards them. Leaving Arrange for Tools also discards
its unsaved changes. Apps cannot start with PLAY, OP push or card taps while
arranging. Keyboard R enters Arrange or confirms; F toggles the selected
app's star in preview.

Star changes in the normal menu save immediately, keeping the current page
visible while the app moves into or out of the favourites group. Preferences
use app IDs in favourites.json beside launch.sh; preserve this file along
with config.json when replacing an installation. Existing favourites are
retained automatically. Missing apps retain their positions when storage is
reconnected. After arranging, newly discovered apps appear after saved entries
within their group. Before the first arrangement, each group uses the normal
app/game and alphabetical order. Each launcher installation keeps its own
preferences. A storage error appears at the bottom of the menu. If CONFIRM
fails, the preview stays open so you can retry or cancel; the saved layout
stays intact.

During the automatic synth countdown, only the eight top-row button LEDs fade
in sequence from WIN to MAC. One complete sweep spans the configured countdown:
with the default eight seconds, each LED fades in for 0.4 seconds, holds at full
brightness for 0.2 seconds, then fades out for 0.4 seconds. The animation uses
the screen's actual countdown deadline and stops when the countdown is cancelled
or an entry is selected. There is no separate animation delay before counting.
The lower buttons and Operator remain dark. Disabling the countdown also disables
this animation; returning from an app does not replay it. Panel sampling drives
the fades independently of menu work. The saved shared LED brightness remains
unchanged, and lamps clear before handing control to an application or stock.

On hardware startup the supervisor also prepares a missing panel LED PWM
channel using the saved stock LED brightness. It verifies the BCM2835 PWM
controller and sets the stock 1-ms inversed output before starting apps. An
already exported channel or matching retained live output is preserved.
Brightness queries remain read-only,
and apps continue to use the launcher brightness API. Missing or invalid stock
settings produce an error rather than an invented brightness default.

PRESET chooses Original Synth. The 8-second default countdown runs alongside
the top-row LED animation and is cancelled by interaction. Set countdown_seconds to 0 to keep the menu open indefinitely.
Hold PLAY + PRESET for 3 seconds to stop an app and return to the launcher.
Hold SHIFT + PLAY + PRESET for 3 seconds to stop it and start the stock synth.
Both gestures work outside the app, even without an app-native Quit.
They do not apply after entering ursengine: it owns the panel at that point.
Reopening the launcher from stock currently requires a service restart/reboot.

Configuration and development
------------------------------
config.json: platform hardware (default); countdown_seconds;
scan_seconds; recovery_seconds; op_sign (-1 or +1); touch_rotation (0/90/180/270);
extra_app_roots (additional absolute paths). Unknown fields fail closed.

python3 launcher.py --check      Validate configuration, no hardware access.
python3 launcher.py --list       List apps, no hardware access.
python3 launcher.py --preview    Display a sample menu on the development host.
SDL_VIDEODRIVER=dummy python3 launcher.py --preview --snapshot /tmp/gr2-launcher-preview.png
python3 -m unittest discover -s tests -v

launch.sh uses isolated Python mode and the absolute installation path.
Drawing uses bundled bitmap glyphs through ctypes/SDL2. No Pygame, Qt,
browser, SDL_ttf, network service or additional Python package is needed.
The supervisor polls the panel at about 1 kHz; the menu redraws only when
necessary, at most 30 Hz. Discovery is bounded to 512 menu entries.

Failure handling and ownership
-------------------------------
The parent exclusively owns panel GPIO/SPI and virtual input. The menu runs
in a child; after selection it closes before the app starts. The parent stays
alive to read recovery buttons and supervise the app. After the app exits it
terminates remaining processes in its dedicated process group, releases keys
and destroys virtual devices before opening the menu again. On handoff to
stock, it restores SPI settings, GPIO8 mode/level and the touchscreen grab.
Vendor startup initializes its remaining state as usual.
The launcher never stops/restarts rs.service, its own parent. It stops only a
competing splashscreen.service before opening the display. Overlay mount settings remain unchanged.
Shared volume updates and restores the Phones mixer per app session. For
ordinary ALSA-default apps, Master uses an app-local softvol stage. Native
DSP apps can retain their own Master gain without double attenuation.
Tools opens an overview with three large touch buttons: Input Check, Screen
Check and App File Manager. Turn OP to select and press OP or PLAY to open.
Each tool has a < Tools button; < Apps returns from the overview. Input Check
keeps panel buttons and encoders diagnostic, including PRESET and OP.
Input Check shows all panel buttons, all 14 encoders and five ADC channels
(including fader, Phones and Master). The ADC is opened only while Tools is
visible or an app requests input_analog. Changed registers are restored before
leaving that diagnostic/app session.

The overview's system panel refreshes once per second while visible. CPU is
aggregate busy time across all cores over the sampling interval (I/O wait is
idle); the first interval displays SAMPLING. RAM used is MemTotal minus
MemAvailable, so reclaimable cache is counted as available. It also shows
uptime, kernel version and free space with usage bars for mounted internal
and USB storage. Multiple USB volumes are combined. Missing statistics show
unavailable/not mounted rather than substituting another filesystem.
These read-only statistics use Linux /proc and existing mount discovery;
no additional runtime dependencies are required.
Powering down: select Original Synth in the launcher, or hold
SHIFT + PLAY + PRESET for three seconds from an app. Once the stock synth
is running, use its normal power-button shutdown. This is the supported
workflow for the initial release. The power button is not handled during
launcher/app sessions; direct shutdown is a future launcher enhancement.

Boot interface 1: the parent sends READY after the first menu frame and PING
once a second. During the menu, a missing UI heartbeat for 3 seconds triggers
cleanup; during an app, the hardware supervisor provides the heartbeat and
recovery gesture. A frozen arbitrary app cannot be detected semantically;
the recovery gesture terminates it. If the supervisor itself fails/hangs,
the firmware hook's independent watchdog terminates its process group.
The boot-status descriptor is never inherited by UI or app processes.

These are process-level recovery mechanisms, not a guarantee against kernel,
driver, storage or power failures. SIGKILL cannot run the parent's hardware
cleanup. Apps must not escape the process group or claim the physical panel.
An unplug during an app can prevent app saves or leave filesystem errors.
Physical orientation and per-game controls require testing on the unit.

Project layout
---------------
launcher.py, launch.sh            Entry points
 gr2launcher/discovery.py         Mounts and manifest-only app discovery
 gr2launcher/hardware.py          Exclusive panel, ADC and input decoder
 gr2launcher/touch.py             Exclusive kernel touchscreen transport
 gr2launcher/bridge.py            App keyboard/mouse virtual input
 gr2launcher/supervisor.py        Protocol, processes, recovery and handoff
 gr2launcher/ui.py, graphics.py   Display-only SDL menu and input diagnostic
build.py, tests/                 Verified bundle and automated checks

Tools opens via its screen button, the final OP menu entry, or keyboard T.
It is separate from application discovery and does not create an app entry.
Tap SCREEN CHECK in Tools for colour bars, full-screen black/white/red/green/
blue fields, grayscale steps, a grid/border pattern and a multitouch view with
a numbered marker, colour, coordinates and trail for each finger. The view
shows the current contact count, reported capacity and peak count; the
instrument reports five contacts. Turn OP or release PLAY/OP push to change
patterns.
Tap the left third for the previous pattern, or elsewhere for the next.
On the touch pattern, drag to inspect alignment and use PREV/NEXT to change.
The top-right TOOLS area returns to input diagnostics on every pattern, even
when its label is hidden to keep solid colours completely unobstructed.
Desktop arrows/Enter change patterns; Escape returns to Tools. The existing
PLAY+PRESET and SHIFT+PLAY+PRESET recovery gestures remain available.
Touch is normalized from kernel axis ranges and transformed once according
to touch_rotation; menu touch does not depend on SDL touch-to-mouse synthesis.

TOOLS / USB NETWORK / SSH provides two independent switches:
- USB NETWORK / SSH connects or disconnects USB networking now. Its displayed
  value comes from the current kernel interface, IPv4 address and SSH service,
  refreshed about every two seconds; it is not a remembered desired state.
- CHECK AT LAUNCHER START saves whether every launcher process should check
  and ensure USB networking/SSH is enabled. It defaults OFF. Turning this on
  does not change the live switch immediately; the two settings are independent.
  A manual OFF remains off for the current session, even with startup checking ON.

Touch either row, or use OP to select and OP push/PLAY to toggle. PRESET or
< TOOLS returns. Working/unknown states do not pretend that a change succeeded;
readback and errors govern the live switch. Application starts wait while USB
changes are running. Normal Tools checks never reset a healthy connection.

OFF disconnects the USB network interface through NetworkManager. It preserves
USB audio/MIDI functions and leaves SSH available on other interfaces. ON reuses
an existing working connection and starts ssh.service only if needed. If a USB
network function is missing, adding it reconnects the composite USB device,
briefly interrupting USB audio/MIDI. The existing functions and descriptors are
preserved. From a cold boot with no gadget, the launcher builds NCM plus the
saved stock audio/MIDI mode (AudioOnly, MidiFiles or AudioMidiFiles). Unknown or
ambiguous configurations produce an error instead of being replaced.

The startup preference is stored in usb-network.json beside launch.sh; preserve
it during updates along with config.json and favourites.json. No stock OS files,
USB-mode preferences or persistent NetworkManager profiles are changed. Existing
compatible profiles are reused; new connections use in-memory profiles only.
This requires the stock configfs USB drivers, NetworkManager/nmcli, iproute2,
udevadm and ssh.service; no additional Python package is needed.

Original Synth still owns its own USB setup and can remove/recreate the gadget
when selected, causing a USB/SSH reconnection. A stock mode without networking can leave USB SSH
unavailable inside Original Synth. The launcher leaves the current
USB setup in place on exit and finishes its own changes before handing over.

Native applications can request input_events plus
input_analog and controls none. They consume the launcher's optional JSON
input feed and create their own virtual gamepad/volume adapter, while the
launcher retains exclusive physical SPI/GPIO/ADC ownership and recovery.
See APP_FORMAT.txt. This interface extension does not alter the firmware hook.

Shared volume: ordinary manifests default to volume alsa, using supervisor-owned
Phones and a private ALSA Master stage. Apps with their own DSP Master gain
can select volume native to share only Phones. See APP_FORMAT.txt for routing and
opt-out profiles. The knobs are sampled before playback begins; settings are
restored after the app tree exits. No extra daemon or firmware update is needed.

Release packages and required inputs
-------------------------------------------
Download gr2-launcher.tar and its checksum for a verified release bundle.
This repository ships launcher source, tests, configuration and build tools.
It contains no third-party applications, firmware or games. Run python3 build.py
to generate and verify your own launcher archive locally. The launcher itself
needs Python 3 and the instrument's existing native graphics/audio interfaces;
application builds are handled by their separate conversion projects.

Multitouch applications can request input_multitouch with input_events to receive
independent tracking IDs for simultaneous contacts. Legacy apps retain their
single-contact event stream. See APP_FORMAT.txt for messages and cancellation.

App file manager and USB eject
------------------------------
Open Tools > APP FILE MANAGER. Tap BROWSE to cycle through mounted internal
storage and USB volumes. Every app directory is shown, including duplicate
copies hidden by the launch menu's USB preference. Invalid manifests show an
error and can be uninstalled. Tap a row to select it; PREV/NEXT or OP scrolls.
Tap TO to select a destination volume (its full apps path is shown when
confirming a copy). REFRESH updates the mounted volumes and directory list.

INSTALL copies the selected expanded app directory to the destination apps
folder; MOVE copies it and then removes the original. Both work between USB
and internal storage. Copying includes data inside the app folder, checks file
hashes, flushes writes and validates the copied manifest before publication.
Existing destination folders and duplicate app IDs are refused. Custom roots
are available for launching only and are excluded from file management.
App archives must first be extracted into apps/<folder>/ on a storage volume.
No app installer or app command is executed by the file manager.

UNINSTALL deletes the selected directory, including saves/settings inside it.
Each operation requires tapping CONFIRM; CANCEL leaves files alone. Data stored
outside the app folder is neither moved nor removed. Relative links inside an
app are preserved; external links and special files cannot be copied. Manifest
paths into the original folder are relocated, but scripts and application
configuration must themselves support a different install directory. No generic
file manager can rewrite hardcoded paths inside arbitrary applications.

EJECT USB flushes writes and uses normal, non-forced unmounts for every mounted
partition of that USB device. Remove the drive only after the screen says
"USB unmounted. Safe to remove." Busy filesystems produce an error; close other
users of the drive and retry. A partial failure may leave some partitions
unmounted; refresh and retry with a remaining mounted partition. The drive
hosting the running launcher cannot be ejected: run the launcher from internal
storage first. Eject does not cut USB power. Operations run in a worker while
the launcher continues processing its watchdog and input; leaving the browser
and launching applications are disabled until the operation finishes.

Some USB volumes are mounted with noexec. The file manager shows this mount
restriction and can still copy/move complete apps to and from that storage.
Native executables cannot run directly there; copying an app back to internal
storage restores its usual execution location. File management validates the
manifest and files without requiring execution permission on the source or
destination. Launch-menu discovery still requires an executable command.
Manifest relocation also handles --option=/path arguments such as save/config
paths. Mount options are never changed by file operations.

Shared encoder response
------------------------
The supervisor supplies GR2_ENCODER_RESPONSE_PATH to its API 2 response module.
OB-Xd, JC303, Surge XT, Vitalium, RaffoSynth, Pianoteq and SunVox use this module for speed-dependent encoder gain, keeping raw
panel events and discrete controls unchanged. Continuous gain rises from 1x
to 4x, ramps up over 100 ms, and drops immediately when turning slows. A pause
over 250 ms, a reversal or SHIFT resets speed history. No motion is queued.
Shared sensitivity defaults are 0.02 normalized travel per slow detent,
0.005 for pitch, and 0.01 for envelope timing. SHIFT halves those steps;
ports choose the appropriate shared profile for each continuous parameter. Other input adapters can adopt
this API without changing the hardware decoder.

Canonical source: gr2launcher/encoder_response.py (MIT, license in file).
Ports retain identical bundled copies for standalone source builds and older
launchers. Update/check them with:
  python3 tools/sync-encoder-response.py /path/to/ob-xd-gr2 /path/to/jc303-gr2
  python3 tools/sync-encoder-response.py --check /path/to/ob-xd-gr2 /path/to/jc303-gr2

Source-only control updates
----------------------------
Each synth port includes its complete fallback response source and builds
independently. No synth imports another synth's files. For Python control-only
changes, an optional updater retains the installed native engine byte-for-byte:
  python3 tools/update-synth-controls.py pack /path/to/port /tmp/controls.tar.gz
On the instrument, close that app and run as root:
  python3 update-synth-controls.py install controls.tar.gz /media/internal/apps/APP_ID
The update contains Python sources and checksums, requires a recognized installed
control revision, verifies the existing release, and atomically selects a new
release. Native binaries, user data and custom app manifests are retained. The
previous release remains available for rollback. Full builds continue to use each
port's own documented source-build workflow; proprietary engines still require
their official user-supplied distribution. Never distribute installed engines.

API 2 timestamps encoder events in Channel.send before app queues. Adapters
use those monotonic timestamps for acceleration, so batched frames preserve
physical cadence. Standalone/older-launcher feeds fall back to a local clock.

The sync tool also copies the complete optional updater into each port's tools/
update-encoder-response.py. Each port can package and install its control update
without any other checkout; --check verifies both bundled code copies.

Native-step precision is an opt-in API-2 capability: StepResponse with
STEP_API_VERSION=2. It accepts explicit native steps or continuous fine increments.
Acceleration is opt-in: fast travel follows the existing speed curve, with ordered
intermediate native values and every received detent retained. Shift stays fine. Existing Acceleration and MidiCCResponse
adapters keep their behavior until migrated. ENCODER_RESPONSE.md records the
cross-port inspection, resolution limits and migration requirements. The shared
file alone cannot infer every application's native parameter grid.

Panel sampling and event timing
-------------------------------
A single panel-owning worker samples independently of menu drawing, filesystem
work, touch delivery, ADC and mixer I/O. Its nominal wait is 250 microseconds
plus the SPI transaction and scheduler delay; this is not a real-time guarantee.
Four transitions still produce one encoder event. Bit maps, Operator direction,
button debounce and recovery hold timing are unchanged. Queued panel events keep
their source monotonic timestamps; no detent multiplier or event coalescing is
introduced. A handoff discards ordinary pre-app actions but retains recognized
recovery. Queue overflow or sampler failure ends the session through the usual
cleanup instead of silently dropping controls. The worker stops before the
panel reader restores/closes its hardware resources.

For bounded, non-audio diagnostics, set GR2_PANEL_DIAGNOSTICS_PATH to a writable
application/data path. The supervisor updates a JSON snapshot at most once per
second with sample/gap counts and the last 256 Operator phase transitions.
Without that variable, no diagnostic file is written. Electrical sample timing
is not an end-to-end control/audio latency measurement.


Temporary saver LED dimming
--------------------------
Compatible apps can request temporary LED dimming through the existing input
socket. The hardware owner retains the normal raw duty and restores it on wake
input, app exit/disconnection, expired requests and normal cleanup. A three-second
lease bounds an unrefreshed request; apps renew once per second. Stale requests
cannot undo a newer wake. Normal preferences, logical lamp states, shared volume,
backlight brightness and PWM configuration remain independent. Low/Medium use
25%/50% of normal duty; Disabled leaves it alone and Off sets LED duty to zero.
No backlight-off saver operation is provided. See APP_FORMAT.txt for details.

Optional USB audio receive recovery
-----------------------------------
On affected instruments, install the current usb_audio_fix.py integration
from gr2-firmware-patcher after updating the launcher. See USB_AUDIO_FIX.md
in that project. The launcher bundle does not enable the workaround by itself.
The wrapper requests supervision with GR2_USB_RECOVERY=1. The launcher consumes
this flag before starting children. It preserves the worker during menu and
app changes, restarts it after an unexpected exit with bounded backoff, and
stops it on return to the stock synth. Session cleanup still targets all
other members of the launcher process group. Check journalctl -u rs.service
for retries. No firmware reinstallation is required.

# Using PyScribBLE

PyScribBLE connects to a CircuitPython board over Bluetooth, lists the Python
files on it, and lets you edit and save them from your phone or tablet, with
the board's serial output in a pane under the editor. This page is how I use it
day to day, screen by screen, plus what the app's messages mean when something
goes wrong. [installation.md](installation.md) covers getting it onto your
device.

## Getting the board ready

The board has to be running a CircuitPython with the Bluetooth workflow, which
the nRF52840 boards (the Circuit Playground Bluefruit, for one) have. If the
CircuitPython on it is too old, the app says "Update CircuitPython on your board
to use PyScribBLE." and there's nothing else to do until you've updated it.

A board only accepts a new pairing while it's in pairing mode, and getting it
there is the one physical step. Press reset, wait for the startup blinks, and
when the light blinks blue quickly, press reset again. The blue blink is short,
so the second press has to be prompt. Entering pairing mode erases the bonds the
board kept with other devices, which matters later if you switch between a
phone and a tablet.

## The first connection

Open the app. The connect screen says "Looking for boards…" and shows the
pairing instructions underneath. Put the board into pairing mode. It shows up in
the list by name, something like CIRCUITPY5919 (the last four characters come
from the board's own Bluetooth address), and the line above the list changes to
"Tap your board to connect." If nothing appears for about ten seconds, the
screen changes to "No boards found yet. Put your board into pairing mode:" with
the same instructions. That usually means the second reset press missed the blue
blink, so I try the two presses again.

Tap the board. The screen reads "Connecting…", then "If asked, accept the
pairing request." The system's pairing dialog appears on top of the app. On an
iPad it's a Bluetooth Pairing Request, on Android a Pair dialog. Accept it.
The files screen appears, with code.py first.

If you cancel the pairing request, the app says "Pairing didn't finish. Press
reset on the board, wait for the fast blue blink, press reset again, then
retry." The board list stays on the screen under that sentence. Do the two
presses, tap the board again, and accept the request this time.

## The files screen

The title is the board's name. Under it are the board's Python files and
settings.toml, each with its size, code.py at the top. Tap a file to open it.
Refresh re-reads the listing from the board. Disconnect closes the link and goes
back to the connect screen, asking about unsaved changes first if there are any.

## Editing and saving

The editor shows the file with syntax colouring and line numbers. The top bar
has Back, the file's name, Console, Reload, and Save, and a status line sits at
the bottom of the screen. As soon as you change something, the name gets a dot
after it (code.py •) and the status line reads "Unsaved changes".

Press Save. The status reads "Saving…", then "Saved", and the board reloads
and runs the new code right away. That reload is CircuitPython's own auto-reload
on a changed file, not something the app does, so the board behaves exactly as
it would after a save over USB. Try putting a `print("hello")` at the top of
code.py, saving, and opening the console (next section) to watch it come
through.

If you stop typing for a minute with unsaved changes, the app saves on its own.
I find this convenient on a phone, where it's easy to put the screen down
mid-edit, but it does mean the board reloads a minute after you pause. Save
sooner if you want it sooner.

Reload throws away your edits and fetches the file from the board again. With
unsaved changes it asks first: "Discard your changes and reload code.py from
the board?"

Back returns to the files screen without saving right away. An edited file
shows "Unsaved changes" under its name there, and the edit is kept. While the
board stays connected, the one-minute auto-save still applies to it, and the
marker clears once it has been written. If you open a different file while one
is edited, the app asks "Save changes to code.py?" Yes saves first; No drops
the edit.

## The console

The Console button in the top bar opens a pane under the editor with the
board's serial output: everything your code prints, any traceback, and the
"soft reboot" banner each time the board reloads. The pane shows "Nothing from
the board yet." until the first output arrives. Clear empties it.

The scrollback belongs to the board, not the file. It survives switching files
and a reconnect, and it starts empty when you connect to a different board.
When the link drops and comes back, the pane shows "Connection lost." and
"Reconnected." on their own lines, so a gap in the output is explained.

Output that arrives while the pane is hidden puts a dot on the button
("Console •") so you know there's something new. **On a phone or tablet the
pane cannot be hidden yet.** Toga, the toolkit the app is built with, ignores
the hide on mobile at the moment. I'm working on that fix in Toga itself. Until
it lands, the pane stays open once shown, and on the iPad it's visible from the
start. You may also see "Console •" while the pane is already showing, which is
the same limitation, not a second one.

## Reconnecting

The app remembers the last board. On the next launch it tries that board first
and the connect screen reads "Reconnecting to CIRCUITPY5919…" with a Choose a
different board button. If the board is on and in range, the files screen
appears with no tap needed. If it isn't, after about ten seconds the screen
goes back to looking for boards. The reconnect uses the pairing both sides
already have, so the board does not need to be in pairing mode for it.

A short drop while you're editing (the board's power dipped, you walked out of
range for a moment) shows "Reconnecting to CIRCUITPY5919…" on the status line,
then the status returns to normal and Save works again. Your edits are kept
throughout.

A longer loss returns you to the connect screen with "Connection to
CIRCUITPY5919 was lost. Your changes are kept." Bring the board back, tap it,
open the file, and the edit is still there.

If Bluetooth is turned off, the connect screen says "Turn on Bluetooth to find
your board." with Retry. Turn it on and tap Retry.

## When something goes wrong

Most problems show up as a sentence on the connect screen or on the editor's
status line. Anything the app didn't expect shows in a dialog with the error's
own text. That one I'd like to hear about.

- "Couldn't connect. Move closer and try again." The board didn't answer in
  time. I move the board and the phone closer together and tap again. If the
  board's light isn't on, it's power, not range.
- "This device remembers an old pairing with the board. Forget the board in
  Bluetooth settings, put it into pairing mode, then tap it again." The board
  forgot this device (usually because it was put into pairing mode for another
  one) while this device kept the old bond. Forget the board in the device's
  Bluetooth settings, put the board into pairing mode, and tap it again. You'll
  get a new pairing request.
- "Pairing didn't finish." The pairing request was cancelled or timed out.
  Pairing mode again, then tap the board again.
- "Allow Bluetooth for PyScribBLE in System Settings." Bluetooth permission was
  declined or revoked. On an iPad or iPhone it's under Settings, Privacy &
  Security, Bluetooth; on Android it's the Nearby devices permission under
  Settings, Apps, PyScribBLE, Permissions. Allow it, then tap Retry.
- "The board is read-only right now. If your code calls storage.remount,
  remove it. Otherwise press reset and try again." The board won't accept
  writes. A `storage.remount` in boot.py or code.py is the usual cause, and a
  reset clears most others.
- "Update CircuitPython on your board to use PyScribBLE." The board's
  CircuitPython is older than the file transfer protocol the app needs.
- "Something went wrong talking to the board." A transfer stalled or
  answered with something the app couldn't parse. Disconnect, reset the board,
  and connect again. If it keeps happening with one file, that file is the
  interesting part.
- "code.py is no longer on the board." The file was deleted on the board
  side (over USB, usually), either since the list was last read or while you had
  it open.
- "code.py isn't a text file." The app only opens text, so it won't show a
  binary file.

The checks I run by hand before a release are in
[manual-checks.md](manual-checks.md).

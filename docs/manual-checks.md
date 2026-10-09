# Manual checks

The automated suites cover everything a fake board can model. These checks need a
person, a Circuit Playground Bluefruit, and a Mac or an Android phone: the Pairing,
Bluetooth state, Dropped connections, and Launch sections are the Mac's, the Android
section is the phone's, and Editing and Console apply on both. Run them before a
release and after any change to `ble/`, `session.py`, or the screens.

Setup: latest CircuitPython on the board, the board within a metre, and the app
running from this checkout: `briefcase dev` on the Mac, or
`briefcase run android -d <device serial>` on the phone (see the README).

## Pairing

- [ ] With the board never bonded to this Mac: the connect screen shows "Looking
      for boards…" and the pairing instructions. Press reset; after the startup
      blinks, press reset again during the fast blue blink. The board appears.
- [ ] Tap it. "Connecting…" then "If asked, accept the pairing request." macOS
      shows a pairing request from CIRCUITPY. Click Connect. The files screen
      appears with code.py first.
- [ ] Repeat the first two steps but click Cancel on the pairing request. The
      connect screen shows the pairing sentence above the board list. Tap the board
      again, accept, and the files screen appears.

## Bluetooth state

- [ ] Turn Bluetooth off in Control Centre and launch the app: the connect screen
      shows "Turn on Bluetooth to find your board." Turn it on and tap Retry.
- [ ] Remove the app's Bluetooth permission in System Settings, Privacy & Security,
      Bluetooth, and relaunch: the screen shows "Allow Bluetooth for PyScribBLE in
      System Settings." Restore it.

## Editing

- [ ] Open code.py. Keywords, strings, and comments are coloured; line numbers show.
- [ ] Edit, then Save. The status reads "Saving…" then "Saved". The board's status
      light shows a reload and the new code runs (put a `print` in code.py and watch
      the serial console over USB, or blink a NeoPixel).
- [ ] Edit and wait a minute without typing. The file saves on its own and the board
      reloads once.
- [ ] Edit, press Back, open settings.toml: "Save changes to code.py?" Yes saves and
      opens settings.toml with TOML colouring. Repeat with No: the edit is gone.
- [ ] Edit, then Reload: the confirm dialog appears; OK restores the board's text.
- [ ] Open code.py, add a line that raises (`1 / 0`), Save, then press Console. The
      pane opens under the code with the reload banner and the traceback naming the
      line. Hide it, fix the line, Save: the button reads "Console •" until you
      open it again.

## Console

- [ ] With the pane shown, press Clear: it empties and shows "Nothing from the
      board yet." until the next output.
- [ ] Press Back, open settings.toml: the pane is still shown with the same
      scrollback.
- [ ] Unplug the board for two seconds and plug it back in: the pane shows
      "Connection lost." then "Reconnected." on their own lines, and output after
      the reconnect keeps arriving.
- [ ] Connect to a different board: the pane is empty.
- [ ] Open settings.toml and edit it so the title reads "settings.toml •", then press
      Console and Hide console: the window keeps its width and Save stays visible
      in every state of the toggle.
- [ ] With the pane hidden, let the board print more than a screen of output, then
      press Console: the pane opens scrolled to the newest lines.

## Android

- [ ] First launch on the phone: Android asks to allow Nearby devices. Deny: the
      connect screen shows "Allow Bluetooth for PyScribBLE in System Settings." with
      Retry. Allow Nearby devices in Settings, Retry: "Looking for boards…" and the
      board appears.
- [ ] Tap the board: Android's pairing dialog appears; Pair. The files screen appears
      with code.py first. Open code.py, edit, Save: the status reads "Saved" and the
      board reloads.
- [ ] Press Console after the save: the pane shows the reload banner. The rest of the
      Editing and Console sections apply unchanged.
- [ ] Turn Bluetooth off in Quick Settings: the connect screen shows "Turn on
      Bluetooth to find your board." Turn it on, Retry: the board reconnects without
      pairing again.
- [ ] Make the board forget its bond while the phone keeps it: press reset, then
      reset again during the fast blue blink (entering pairing mode erases the
      board's bonds). Tap the board: "This device remembers an old pairing with the
      board." appears. Forget the board in the phone's Bluetooth settings, tap it
      again, Pair: the files screen returns.

## Dropped connections

- [ ] While editing, unplug the board's power for two seconds and plug it back in.
      The status reads "Reconnecting to CIRCUITPY…", then returns to "Unsaved
      changes" with Save enabled, and Save writes the edit.
- [ ] While editing, move the board out of range for a minute. The connect screen
      shows "Connection to CIRCUITPY was lost. Your changes are kept." Bring it
      back, tap it, open code.py: the edit is still there.
- [ ] Quit with an unsaved edit: "Save changes to code.py?" Yes saves and quits.
- [ ] While editing, turn Bluetooth off in Control Centre. The connect screen shows
      "Turn on Bluetooth to find your board." with Retry. Turn Bluetooth on and tap
      Retry: "Reconnecting to CIRCUITPY…", then the files screen, and the edit is
      still there.
- [ ] Make the board forget its bond while this Mac keeps it: press reset, then reset
      again during the fast blue blink (entering pairing mode erases the board's
      bonds). Tap the board. The screen shows "This device remembers an old pairing
      with the board." rather than "Disconnected, changes kept". Forget the board
      in System Settings, Bluetooth, and pair again.

## Launch

- [ ] Quit and relaunch with the board powered: "Reconnecting to CIRCUITPY…" then
      the files screen, with no tap needed.
- [ ] Relaunch with the board off: after about ten seconds the connect screen falls
      back to scanning.

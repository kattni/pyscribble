# Installing PyScribBLE on a phone or tablet

PyScribBLE isn't in an app store. To run it on an iPhone, an iPad, or an Android
phone, you build it from this repository with Briefcase and put it on your own
device, the same way I do. This page walks through that for both platforms. The
Mac build in this repository is my test rig for the shared code, and I'm not
documenting it here.

One honest note before we start. As I write this, the iPad build has been
through the whole workflow against a real board (an iPhone uses the same build,
which I haven't tried). The Android build compiles, but I haven't run it on a
phone yet. If you get there before I do, the troubleshooting notes at the end of
[usage.md](usage.md) are where I'd expect the first surprises to show up.

## What you need

- A Mac, for the iOS build. Xcode only runs on macOS. Briefcase can build the
  Android app from Linux or Windows too, but I've only done it from a Mac, so
  that's what I describe.
- Python 3.14 and [uv](https://docs.astral.sh/uv/), which the checkout uses
  to make its virtual environment.
- A CircuitPython board with the Bluetooth workflow. I use a Circuit
  Playground Bluefruit, and the other nRF52840 boards have it too. The board needs a
  recent CircuitPython (the app checks the file transfer protocol version and
  tells you if it's too old).
- The device itself. An iPhone or iPad on iOS 16 or later (Developer Mode, below,
  arrived with 16), or a phone on Android 12 or later. The iOS Simulator and the
  Android emulator have no Bluetooth, so the app stops at "Turn on Bluetooth to
  find your board." there and never shows a board.

## Setting up the checkout

Clone the repository, then from inside it:

```console
uv venv --python 3.14
uv pip install --group dev
scripts/build-toga-wheels.sh
```

The first line makes a virtual environment in `.venv`. The second installs
Briefcase, Toga, the console widget, and the test tools. Everything below runs
Briefcase from that environment as `.venv/bin/briefcase`.

The third line builds the wheels the app's requirements expect in `dist/toga/`.
It takes a minute. One is the console widget,
[toga-console](https://github.com/beeware/toga-console): the pane that shows the
board's serial output. Android's build refuses a source directory, so every
platform installs it as a wheel. The rest are Toga. For now the app runs on a
commit of Toga's main branch, because the fix that lets the console pane hide
hasn't been released yet, and Briefcase only installs prebuilt wheels into an
iOS app. Once the next Toga release is out, the Toga part of this step goes
away.

## iPhone and iPad

### Xcode and an Apple ID

Install Xcode from the App Store and open it once so it can finish installing
the iOS platform. Then add your Apple ID under Xcode, Settings, Accounts. A free
Apple ID is enough to install on your own device. The catch is that a free
account's signing profile expires after seven days, after which the app won't
open until you run it from Xcode again. A paid developer account stretches that
to a year, and I'd only pay for it if the seven-day cycle becomes annoying.

### The device

Connect the device to the Mac with a cable and tap Trust when it asks. Then
turn on Developer Mode: Settings, Privacy & Security, Developer Mode, followed by
a restart. (The switch appears only after the device has been connected to a Mac
with Xcode, which is why the cable comes first. After the first time, Xcode can
usually reach the device over wifi, but the cable is the reliable route.)

### Your own bundle identifier

The project is generated with my bundle identifier, `com.kattni.pyscribble`, and
Apple lets only one team register an identifier. Before you create the project,
change the `bundle` line under `[tool.briefcase]` in `pyproject.toml` from
`com.kattni` to a reverse-domain name of your own, such as `com.example`. (If you
forget, Xcode says "Failed to register bundle identifier"; changing the Bundle
Identifier on the PyScribBLE target in Signing & Capabilities fixes it too.)

### Building and installing

From the checkout:

```console
.venv/bin/briefcase create iOS
.venv/bin/briefcase open iOS
```

The first command generates an Xcode project under `build/pyscribble/ios/xcode/`,
downloads the Python support package for iOS, and installs the app's requirements
into the project. That takes a few minutes. The second opens the project in Xcode.

In Xcode, pick your device as the run destination at the top of the window,
and press Run. The first time, Xcode asks you to choose your team under
Signing & Capabilities for the PyScribBLE target. Pick the one your Apple ID
created. Xcode builds (several minutes the first time; this is normal),
installs, and launches the app.

With a free account, the device refuses to open the app the first time and
shows an "Untrusted Developer" alert. Go to Settings, General, VPN & Device
Management, tap your Apple ID under Developer App, and trust it. Then open
PyScribBLE again.

On its first launch the app asks for Bluetooth access with the sentence
"PyScribBLE connects to your CircuitPython board over Bluetooth." Allow it. If
you decline, the connect screen says so and offers Retry once you've changed
your mind in Settings.

### Updating

After pulling new code, sync it into the Xcode project and run again from Xcode:

```console
.venv/bin/briefcase update iOS
.venv/bin/briefcase open iOS
```

A plain update copies the app's code but doesn't touch its requirements. If those
changed, add `-r` so they're reinstalled: `.venv/bin/briefcase update iOS -r`.
That means a new pin in `pyproject.toml`, such as caerulea's or toga-code-editor's,
or new wheels in `dist/toga/`, such as a rebuilt console widget. A project created
before the app moved to the caerulea Bluetooth library needs `-r` once too, because
without it the project doesn't have caerulea at all.

## Android

### The phone

The app needs Android 12 or later. Turn on USB debugging: Settings, About
phone (Software information on a Samsung), tap Build number seven times, then
Settings, Developer options, USB debugging. Connect the phone with a cable and
accept the "Allow USB debugging" prompt on the phone.

### Building and installing

Briefcase downloads its own Android SDK and a Java runtime the first time you
build for Android. That's a few gigabytes and a long wait, once, and partway
through it stops to ask you to accept the Android SDK licences, so stay near the
terminal rather than walking away. After that, each build is a Gradle run of a
few minutes.

With the wheels from the setup in `dist/toga/`, run:

```console
.venv/bin/briefcase run android -d <device serial>
```

Pass `-d` with no serial and Briefcase lists the connected devices with their
serials, then asks which one to use. (Leaving `-d` out altogether starts
Briefcase's Android emulator instead, which has no Bluetooth.) The run creates
the project, builds the APK, installs it, launches it, and streams the app's log
back to your terminal. Leave the terminal open, because that log is where an
uncaught error shows up.

On its first launch the app asks to allow Nearby devices. Allow it. If you deny
it, the connect screen shows "Allow Bluetooth for PyScribBLE in System
Settings." with a Retry button. (That sentence is the Mac's wording; on the
phone the permission lives under Settings, Apps, PyScribBLE, Permissions,
Nearby devices.) Allow it there and tap Retry.

### Updating

Briefcase runs the build it already has unless you ask it to pick up changes.
After pulling new code:

```console
.venv/bin/briefcase run android -u -d <device serial>
```

After rebuilding the wheels in `dist/toga/`, use `-r` instead so the new wheels
are installed. `-u` and `-r` can be combined.

One more case, which matters if you pull a change to the Android settings in
`pyproject.toml`, such as `build_gradle_extra_content`, which builds the Java
classes the app's Bluetooth library needs. Briefcase applies those settings only
when it creates the project, so neither flag picks the change up. Remove the
generated project and let the next run create it again:

```console
rm -rf build/pyscribble/android
.venv/bin/briefcase run android -d <device serial>
```

A project created before the app moved to the caerulea Bluetooth library needs
this once too.

## Next

[usage.md](usage.md) covers getting the board into pairing mode, what each
screen does, and what the app's messages mean when something goes wrong.

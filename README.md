# PyScribBLE

A mobile Bluetooth CircuitPython editor. PyScribBLE connects to a CircuitPython
board over Bluetooth Low Energy, lists the Python files on it, and lets you edit
and save them with syntax highlighting. It is built with BeeWare: Toga for the
interface, Briefcase for packaging, and
[toga-code-editor](https://github.com/kattni/toga-code-editor) for the editor.

Version 1 runs on the iPad (an iPhone uses the same build, untried so far), and on
macOS as the test rig for the shared code; the Android build is in place and
waiting for its first run on a phone.

## Documentation

- [docs/installation.md](docs/installation.md): building the app and putting it on
  an iPhone, an iPad, or an Android phone.
- [docs/usage.md](docs/usage.md): pairing a board, each screen, and what the app's
  messages mean.

## Setup

```console
uv venv --python 3.14
uv pip install --group dev
uv pip install -e packages/toga-console
scripts/build-toga-wheels.sh
uv pip install --group probe
```

The third line installs the console widget developed in this repository. The
fourth builds wheels of Toga's main branch into `dist/toga/`: the app runs on a
pinned Toga commit for the display=none fix until the release after 0.5.7, and
Briefcase installs only wheels on iOS and macOS. The last line is optional and
installs the bleak-based dev probe.

## Run

```console
.venv/bin/briefcase dev
```

The first launch asks for Bluetooth permission. To pair a new board, press its
reset button, and press it again when the light blinks blue quickly.

## Android

The app targets Android 12 and later. The build needs the console widget as a wheel
and uses the vendored Briefcase template under `android/template/`, which carries
the Java bridge for Bluetooth:

```console
(cd packages/toga-console && uv build)
.venv/bin/briefcase run android -d <device serial>
```

Pass `-d` with no serial to be shown the connected phones and pick one; leaving
`-d` out altogether starts Briefcase's emulator, which has no Bluetooth. Briefcase
runs the build it already has: after changing the app's code, add `-u` so it is
updated first, and after rebuilding the wheel, add `-r` so the new wheel is
installed and the app rebuilt (Briefcase re-reads the requirements only on create
and update):

```console
.venv/bin/briefcase run android -r -d <device serial>
```

After a change under `android/template/` (the Java bridge), neither flag helps:
the template is rendered only when the project is created, so remove the project
and let the next run create it again. An old project would run the old Java
against the new Python, and every connect would time out, with only a "the
listener failed" line from BleBridge in the log Briefcase streams to show why:

```console
rm -rf build/pyscribble/android
```

The hardware tests run on the phone with the same board the Mac uses, after the app
has been run once, allowed Nearby devices, and paired with the board:

```console
.venv/bin/briefcase run android --test -d <device serial> -- -m hardware --board CIRCUITPY5919
```

## Test

```console
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/pytest
```

With a bonded board nearby, the opt-in hardware tests check the transport and
protocol against the real thing. They write one scratch file and delete it:

```console
.venv/bin/pytest -m hardware --board CIRCUITPY -v -s
```

`docs/manual-checks.md` lists the checks that need a person.

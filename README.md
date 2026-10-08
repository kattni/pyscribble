# PyScribBLE

A mobile Bluetooth CircuitPython editor. PyScribBLE connects to a CircuitPython
board over Bluetooth Low Energy, lists the Python files on it, and lets you edit
and save them with syntax highlighting. It is built with BeeWare: Toga for the
interface, Briefcase for packaging, and
[toga-code-editor](https://github.com/kattni/toga-code-editor) for the editor.

Version 1 runs on macOS and is headed for iOS and Android. The design is in
`docs/superpowers/specs/`.

## Setup

```console
uv venv --python 3.14
uv pip install --group dev
uv pip install -e packages/toga-console   # the console widget, developed in this repo
uv pip install --group probe   # optional: the bleak-based dev probe
```

## Run

```console
.venv/bin/briefcase dev
```

The first launch asks for Bluetooth permission. To pair a new board, press its
reset button, and press it again when the light blinks blue quickly.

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

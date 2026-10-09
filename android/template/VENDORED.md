# Vendored Briefcase Android template

A copy of the `v0.4.5` tag of https://github.com/beeware/briefcase-android-gradle-template,
taken with `git archive` on 2026-10-08, so that this app can ship the Java bridge the
Android Bluetooth transport needs (`BleBridge.java` and `IBleListener.java` under
`{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/`). Those two files and
this note are the only additions; nothing upstream is edited. The minimum Android
version comes from `min_os_version` in `pyproject.toml`, not from here.

To refresh after a Briefcase upgrade: delete everything here except this note and the two
Java files, run the same `git archive` for the new tag, and re-create the Android project
(`rm -rf build/pyscribble/android && briefcase create android`).

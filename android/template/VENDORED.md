# Vendored Briefcase Android template

A copy of https://github.com/beeware/briefcase-android-gradle-template at commit
`32244ad8bd608cc451f05718d07f2e3429541333`, the head of its `v0.4.5` branch and the
`app_template_hash` that Briefcase 0.4.5 pins, taken with `git archive` on 2026-10-08.
It exists so that this app can ship the Java bridge the Android Bluetooth transport
needs (`BleBridge.java` and `IBleListener.java` under
`{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/`). Those two files and
this note are the only additions; nothing upstream is edited. The minimum Android
version comes from `min_os_version` in `pyproject.toml`, not from here.

Briefcase checks a template's hash only for templates it fetches itself, never for a
local path like this one, so the commit above is the only record of what this copy is.

To refresh after a Briefcase upgrade, find the commit the new Briefcase pins
(`app_template_hash` in `briefcase/platforms/android/gradle.py`; `<sha>` below is its
bare hex, without the `sha1:` prefix), extract it into a scratch directory, and diff
before replacing anything:

```console
git clone https://github.com/beeware/briefcase-android-gradle-template /tmp/android-template
mkdir /tmp/android-template-new
git -C /tmp/android-template archive <sha> | tar -x -C /tmp/android-template-new
diff -r /tmp/android-template-new android/template   # the two Java files and this note as "Only in"; the rest is what upstream changed
```

Then delete everything here except this note and the two Java files, copy the
extracted tree in, record the new commit above, and re-create the Android project
(`rm -rf build/pyscribble/android && briefcase create android`).

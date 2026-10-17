#!/usr/bin/env bash
# Build Toga's wheels from one commit of its main branch into dist/toga/.
#
# PyScribBLE runs on Toga main until the release after 0.5.7, which carries the
# display=none fix the console pane needs. Briefcase installs only wheels on iOS
# and macOS, so the app's platform requirements in pyproject.toml point at the
# wheels this builds. Every Toga package pins the others to its exact version,
# so all of them come from the same commit. Rerun after changing TOGA_COMMIT,
# and update the wheel names in pyproject.toml to the new version.
set -euo pipefail

TOGA_COMMIT=9fa72cc33d7618d39bd1845db26815e4511a4970

root=$(cd "$(dirname "$0")/.." && pwd)
out="$root/dist/toga"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# A clone with tags, so setuptools_scm can name the version.
git clone --quiet --filter=blob:none https://github.com/beeware/toga.git "$work/toga"
git -C "$work/toga" checkout --quiet "$TOGA_COMMIT"

rm -rf "$out"
mkdir -p "$out"
for package in travertino core dummy cocoa iOS android; do
    uv build --quiet --wheel --out-dir "$out" "$work/toga/$package"
done
ls "$out"

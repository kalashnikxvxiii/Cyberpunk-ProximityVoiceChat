#!/usr/bin/env bash
# Packages a release from the binaries GitHub built for its tag (.github/workflows/release.yml),
# with the face archive built here from the game files, and publishes it as a GitHub Release.
#   tools/release.sh v0.3.0            wait for the tag's build, download it, make dist/ (package.sh)
#   tools/release.sh v0.3.0 --publish  publish dist/ as the GitHub Release of that tag
# Test the zip in the game between the two.
set -euo pipefail
cd "$(dirname "$0")/.."

tag=${1:?usage: tools/release.sh v<version> [--publish]}
v=${tag#v}
version=$(sed -n 's/^version = "\(.*\)"/\1/p' Cargo.toml | head -1)
[ "${v%%-*}" = "$version" ] || { echo "$tag doesn't match version $version in Cargo.toml" >&2; exit 1; }
# The zips carry Cargo.toml's version; a suffixed tag (rc) only makes the release a pre-release.
v=$version
win=target/x86_64-pc-windows-msvc/release

if [ "${2:-}" = --publish ]; then
  for f in "dist/VoiceChat-$v.zip" "dist/VoiceChat-relay-$v.zip" "dist/SHA256SUMS-$v.txt" "dist/NOTES-$v.md"; do
    [ -f "$f" ] || { echo "$f missing: run tools/release.sh $tag first" >&2; exit 1; }
  done
  (cd dist && sha256sum -c --quiet "SHA256SUMS-$v.txt")
  notes=$(mktemp)
  trap 'rm -f "$notes"' EXIT
  {
    cat "dist/NOTES-$v.md"
    printf '\n## Install\n\nExtract `VoiceChat-%s.zip` into the game folder (the one with `bin` and `red4ext`), then open the CET overlay: the guided setup starts. Needs NightCoop and Cyber Engine Tweaks; every player needs the same version. `VoiceChat-relay-%s.zip` is only for manual mode without NightCoop.\n' "$v" "$v"
  } >"$notes"
  pre=()
  [ "${tag#v}" = "$v" ] || pre=(--prerelease)
  gh release create "$tag" "${pre[@]}" --verify-tag --title "VoiceChat $tag" --notes-file "$notes" \
    "dist/VoiceChat-$v.zip" "dist/VoiceChat-relay-$v.zip" "dist/SHA256SUMS-$v.txt"
  exit 0
fi

face=target/face/VoiceChatFace.archive
[ -f "$face" ] || { echo "$face missing: python3 -I tools/face/build_archive.py \"<game dir>\" target/face" >&2; exit 1; }
run=$(gh run list --workflow release.yml --branch "$tag" --event push --limit 1 --json databaseId --jq '.[0].databaseId')
[ -n "$run" ] || { echo "no Release run for $tag yet: push the tag first (git push origin $tag)" >&2; exit 1; }
gh run watch "$run" --exit-status >/dev/null
rm -f "$win/VoiceChat.dll" "$win/vc-server.exe" target/release/vc-server
gh run download "$run" -n windows -D "$win"
gh run download "$run" -n linux -D target/release
chmod +x target/release/vc-server
VC_PREBUILT=1 tools/package.sh
echo "Test dist/VoiceChat-$v.zip in the game, then: tools/release.sh $tag --publish"

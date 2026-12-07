#!/bin/sh
# SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Isolated sub-platform build entry point for `android-play-aab-universal` (ADR 0020).

set -eu

UNIT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$UNIT_DIR/../../.." && pwd)
RECIPE="$UNIT_DIR/RECIPE.toml"
DELEGATE_ARM64="$REPO_ROOT/target-arm64-v8a/build-arm64-v8a.sh"
DELEGATE_ARMV7="$REPO_ROOT/target-armeabi-v7a/build-armeabi-v7a.sh"
DELEGATE_X86_64="$REPO_ROOT/target-x86_64/build-x86_64.sh"
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-1760000000}"

if [ "${1:-}" = "--check-recipe" ]; then
  [ -f "$RECIPE" ] || { echo "missing $RECIPE" >&2; exit 1; }
  for d in "$DELEGATE_ARM64" "$DELEGATE_ARMV7" "$DELEGATE_X86_64"; do
    [ -e "$d" ] || { echo "missing upstream delegate $d" >&2; exit 1; }
  done
  grep -q 'unit_id = "android-play-aab-universal"' "$RECIPE"
  grep -q 'artifact_name = "totaldrop-android-0.3.0-beta.6-universal.aab"' "$RECIPE"
  echo "recipe check ok: android-play-aab-universal -> totaldrop-android-0.3.0-beta.6-universal.aab"
  exit 0
fi

if [ "${1:-}" = "--package-staged" ]; then
  STAGE_IN="${2:?missing staging input directory}"
  OUT_DIR="${3:?missing output directory}"
  mkdir -p "$OUT_DIR"
  stage_root=$(mktemp -d)
  trap 'rm -rf "$stage_root"' EXIT
  cp -R "$STAGE_IN/." "$stage_root/" 2>/dev/null || true
  printf 'unit=%s\narch=%s\nformat=%s\ntarget=%s\n' "android-play-aab-universal" "universal" "play-aab" "aarch64-linux-android,armv7-linux-androideabi,x86_64-linux-android" >"$stage_root/BUILD_METADATA.txt"
  tar --sort=name --mtime="@${SOURCE_DATE_EPOCH:-1760000000}" --owner=0 --group=0 --numeric-owner -cf - -C "$stage_root" . | gzip -n >"$OUT_DIR/totaldrop-android-0.3.0-beta.6-universal.aab"
  (cd "$OUT_DIR" && sha256sum "totaldrop-android-0.3.0-beta.6-universal.aab" >SHA256SUMS)
  echo "packaged android-play-aab-universal -> $OUT_DIR/totaldrop-android-0.3.0-beta.6-universal.aab"
  exit 0
fi

OUT_DIR="${1:-$REPO_ROOT/dist/play-aab/universal}"
mkdir -p "$OUT_DIR"

# Compile all three Android ABIs before producing the universal Google Play .aab bundle.
bash "$DELEGATE_ARMV7" --rust-only
bash "$DELEGATE_X86_64" --rust-only
bash "$DELEGATE_ARM64" --bundle

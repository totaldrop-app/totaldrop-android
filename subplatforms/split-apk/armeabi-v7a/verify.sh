#!/bin/sh
# SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Isolated sub-platform artifact & provenance verifier for `android-split-apk-armeabi-v7a` (ADR 0020).

set -eu

UNIT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$UNIT_DIR/../../.." && pwd)
RECIPE="$UNIT_DIR/RECIPE.toml"
WORKFLOW="$REPO_ROOT/.github/workflows/pkg-split-apk-armeabi-v7a.yml"

if [ "${1:-}" = "--check-recipe" ]; then
  [ -f "$RECIPE" ] || { echo "missing $RECIPE" >&2; exit 1; }
  [ -f "$WORKFLOW" ] || { echo "missing workflow $WORKFLOW" >&2; exit 1; }
  sh -n "$UNIT_DIR/build.sh"
  sh -n "$UNIT_DIR/verify.sh"
  grep -q 'subplatforms/split-apk/armeabi-v7a/' "$WORKFLOW"
  # PR dry-run packaging checks must never request OIDC or attestation write scopes.
  python3 - "$WORKFLOW" <<'PY'
import re, sys

wf = sys.argv[1]
text = open(wf, encoding="utf-8").read()
forbidden = {"id-token", "attestations"}

def check_perm_mapping(mapping, scope):
    if isinstance(mapping, str):
        if mapping.strip().lower() == "write-all":
            sys.exit(f"forbidden permissions: write-all ({scope}) in {wf}")
        return
    if isinstance(mapping, dict):
        for k, v in mapping.items():
            key = str(k).strip().lower()
            val = str(v).strip().lower()
            if key in forbidden and val == "write":
                sys.exit(f"forbidden {key}: write permission ({scope}) in {wf}")

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None

if yaml is not None:
    doc = yaml.safe_load(text) or {}
    if isinstance(doc, dict):
        check_perm_mapping(doc.get("permissions"), "workflow")
        jobs = doc.get("jobs")
        if isinstance(jobs, dict):
            for jname, job in jobs.items():
                if isinstance(job, dict):
                    check_perm_mapping(job.get("permissions"), f"job:{jname}")
else:
    def strip_comment(line):
        in_s = in_d = False
        for i, ch in enumerate(line):
            if ch == "'" and not in_d:
                in_s = not in_s
            elif ch == '"' and not in_s:
                in_d = not in_d
            elif ch == "#" and not in_s and not in_d:
                return line[:i]
        return line

    def unquote(s):
        s = s.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
            return s[1:-1].strip()
        return s

    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = strip_comment(lines[i]).rstrip()
        if not raw.strip():
            i += 1
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        m = re.match(r'^["\']?permissions["\']?\s*:(.*)$', raw.strip())
        if not m:
            i += 1
            continue
        rest = m.group(1).strip()
        if rest:
            if rest.startswith("{") and rest.endswith("}"):
                for pair in rest[1:-1].split(","):
                    if ":" in pair:
                        k, v = pair.split(":", 1)
                        check_perm_mapping({unquote(k): unquote(v)}, "permissions")
            else:
                check_perm_mapping(unquote(rest), "permissions")
            i += 1
            continue
        i += 1
        while i < len(lines):
            sub = strip_comment(lines[i]).rstrip()
            if not sub.strip():
                i += 1
                continue
            sub_indent = len(sub) - len(sub.lstrip(" "))
            if sub_indent <= indent:
                break
            if ":" in sub:
                k, v = sub.strip().split(":", 1)
                check_perm_mapping({unquote(k): unquote(v)}, "permissions")
            i += 1
PY
  echo "verify check ok: android-split-apk-armeabi-v7a"
  exit 0
fi

ART_DIR="${1:?usage: verify.sh [--check-recipe | <artifact-dir>]}"
[ -f "$ART_DIR/totaldrop-android-0.3.0-beta.6-armeabi-v7a.apk" ] || { echo "missing artifact $ART_DIR/totaldrop-android-0.3.0-beta.6-armeabi-v7a.apk" >&2; exit 1; }
[ -s "$ART_DIR/totaldrop-android-0.3.0-beta.6-armeabi-v7a.apk" ] || { echo "empty artifact $ART_DIR/totaldrop-android-0.3.0-beta.6-armeabi-v7a.apk" >&2; exit 1; }
[ -f "$ART_DIR/SHA256SUMS" ] || { echo "missing $ART_DIR/SHA256SUMS" >&2; exit 1; }
(cd "$ART_DIR" && sha256sum -c SHA256SUMS)
echo "artifact verified: $ART_DIR/totaldrop-android-0.3.0-beta.6-armeabi-v7a.apk"

#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Android Modernization, Material 3, Manifest, and Invariant Checker.

Verifies:
1. Manifest configurations:
   - Predictive back (`enableOnBackInvokedCallback="true"`) on mobile and TV
   - RTL layout support (`supportsRtl="true"`)
   - Verified App Links (`autoVerify="true"` for https://totaldrop.app/r)
   - Zero ambient permissions (no camera/audio/ad IDs in totaldrop-android)
2. Gradle build configurations:
   - targetSdk and compileSdk versions (36 for TV, 37 for mobile)
   - minSdk preservation (31 for TV, 35 for mobile)
   - 16 KB page-aligned uncompressed jniLibs (`useLegacyPackaging = false`)
   - Cargokit compileSdkVersion 36, minSdkVersion 19
3. Material 3, Lifecycle, and Insets handling:
   - TV Aurora dark palette tokens (Night #140E33, Night-2 #1E1648, Glow #A68BFF, Paper #F4F2FB)
   - Rejection of dynamic wallpaper extraction (dynamicDarkColorScheme) on Android TV
   - Flutter M3 Expressive theme tokens, useMaterial3 flag, and edge-to-edge bar contrast flags
   - TV 5% overscan padding (24-48dp)
   - Flutter IME inset handling avoiding double-padding across all `lib/ui/**/*.dart` files
   - Mobile MainActivity lifecycle teardown guarded by `isFinishing`
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent

ANDROID_NS = "http://schemas.android.com/apk/res/android"
TOOLS_NS = "http://schemas.android.com/tools"


def parse_xml_file_or_string(content_or_path: str | Path) -> ET.Element:
    """Parses XML from a file path or raw string."""
    if isinstance(content_or_path, Path) or (
        isinstance(content_or_path, str) and os.path.exists(content_or_path)
    ):
        path = Path(content_or_path)
        return ET.parse(path).getroot()
    return ET.fromstring(content_or_path)


def read_file_or_string(content_or_path: str | Path) -> str:
    """Reads text from file path or returns string directly."""
    if isinstance(content_or_path, Path) or (
        isinstance(content_or_path, str) and os.path.exists(content_or_path)
    ):
        return Path(content_or_path).read_text(encoding="utf-8")
    return str(content_or_path)


def strip_c_style_comments(text: str) -> str:
    """Strips `//` line comments and `/* ... */` block comments while preserving string literals."""
    out: List[str] = []
    i = 0
    n = len(text)
    in_single = False
    in_double = False
    in_triple_double = False

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""

        if in_triple_double:
            if text[i : i + 3] == '"""':
                out.append('"""')
                i += 3
                in_triple_double = False
            else:
                out.append(ch)
                i += 1
            continue

        if in_double:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if in_single:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue

        # Not inside a string literal
        if text[i : i + 3] == '"""':
            out.append('"""')
            i += 3
            in_triple_double = True
        elif ch == '"':
            out.append(ch)
            i += 1
            in_double = True
        elif ch == "'":
            out.append(ch)
            i += 1
            in_single = True
        elif ch == "/" and nxt == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and nxt == "*":
            i += 2
            while i < n - 1 and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i = min(n, i + 2)
            out.append(" ")
        else:
            out.append(ch)
            i += 1

    return "".join(out)


def _extract_braced_block(code: str, open_brace_index: int) -> Optional[Tuple[str, int]]:
    """Extracts the substring inside a brace-balanced `{ ... }` block starting at `open_brace_index`.

    Returns `(inner_text, close_brace_index)` or `None` if unbalanced.
    """
    if open_brace_index < 0 or open_brace_index >= len(code) or code[open_brace_index] != "{":
        return None
    depth = 0
    i = open_brace_index
    n = len(code)
    in_single = False
    in_double = False

    while i < n:
        ch = code[i]
        if in_double:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue
        if in_single:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue

        if ch == '"':
            in_double = True
        elif ch == "'":
            in_single = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return code[open_brace_index + 1 : i], i
        i += 1

    return None


def _extract_kotlin_method_body(code: str, method_name: str) -> Optional[str]:
    """Extracts the brace-balanced body of an overridden Kotlin method."""
    pattern = rf"\boverride\s+fun\s+{re.escape(method_name)}\s*\([^)]*\)\s*(?::\s*[^\s{{]+)?\s*\{{"
    match = re.search(pattern, code, re.DOTALL)
    if not match:
        return None
    block = _extract_braced_block(code, match.end() - 1)
    return block[0] if block is not None else None


# ---------------------------------------------------------------------------
# Manifest Verification
# ---------------------------------------------------------------------------

def verify_manifest_predictive_back(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies android:enableOnBackInvokedCallback='true' is declared on <application>."""
    root = parse_xml_file_or_string(content_or_path)
    app = root.find("application")
    if app is None:
        return False, "Missing <application> element in manifest"
    val = app.attrib.get(f"{{{ANDROID_NS}}}enableOnBackInvokedCallback")
    if val != "true":
        return False, f"android:enableOnBackInvokedCallback is '{val}', expected 'true'"
    return True, "android:enableOnBackInvokedCallback='true' verified"


def verify_manifest_supports_rtl(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies android:supportsRtl='true' is declared on <application>."""
    root = parse_xml_file_or_string(content_or_path)
    app = root.find("application")
    if app is None:
        return False, "Missing <application> element in manifest"
    val = app.attrib.get(f"{{{ANDROID_NS}}}supportsRtl")
    if val != "true":
        return False, f"android:supportsRtl is '{val}', expected 'true'"
    return True, "android:supportsRtl='true' verified"


def verify_manifest_app_links(
    content_or_path: str | Path,
    expected_host: str = "totaldrop.app",
    expected_path: str = "/r",
) -> Tuple[bool, str]:
    """Verifies verified App Links intent-filter (autoVerify='true' for https://totaldrop.app/r)."""
    root = parse_xml_file_or_string(content_or_path)
    for intent_filter in root.findall(".//intent-filter"):
        auto_verify = intent_filter.attrib.get(f"{{{ANDROID_NS}}}autoVerify")
        if auto_verify == "true":
            actions = [
                a.attrib.get(f"{{{ANDROID_NS}}}name")
                for a in intent_filter.findall("action")
            ]
            categories = [
                c.attrib.get(f"{{{ANDROID_NS}}}name")
                for c in intent_filter.findall("category")
            ]
            has_view = "android.intent.action.VIEW" in actions
            has_default = "android.intent.category.DEFAULT" in categories
            has_browsable = "android.intent.category.BROWSABLE" in categories

            matched_data = False
            for data in intent_filter.findall("data"):
                scheme = data.attrib.get(f"{{{ANDROID_NS}}}scheme")
                host = data.attrib.get(f"{{{ANDROID_NS}}}host")
                path = data.attrib.get(f"{{{ANDROID_NS}}}path")
                if scheme == "https" and host == expected_host and path == expected_path:
                    matched_data = True
                    break

            if has_view and has_default and has_browsable and matched_data:
                return True, f"Verified App Link filter found for https://{expected_host}{expected_path}"

    return False, f"No verified App Link filter (autoVerify='true') found for https://{expected_host}{expected_path}"


def verify_manifest_prohibited_permissions(
    content_or_path: str | Path,
    prohibited_permissions: Optional[Set[str]] = None,
) -> Tuple[bool, List[str]]:
    """Verifies that none of the prohibited permissions are requested in <uses-permission> without node='remove'."""
    if prohibited_permissions is None:
        prohibited_permissions = {
            "android.permission.CAMERA",
            "android.permission.RECORD_AUDIO",
            "com.google.android.gms.permission.AD_ID",
            "android.permission.ACCESS_ADSERVICES_AD_ID",
            "android.permission.ACCESS_FINE_LOCATION",
            "android.permission.ACCESS_COARSE_LOCATION",
        }

    root = parse_xml_file_or_string(content_or_path)
    violations = []

    for perm in root.findall("uses-permission"):
        name = perm.attrib.get(f"{{{ANDROID_NS}}}name")
        node_action = perm.attrib.get(f"{{{TOOLS_NS}}}node")
        if name in prohibited_permissions and node_action != "remove":
            violations.append(f"Prohibited permission requested: {name} (tools:node != remove)")

    if violations:
        return False, violations
    return True, ["No prohibited permissions requested"]


def verify_manifest_explicit_permission_removals(
    content_or_path: str | Path,
    required_removals: Optional[Set[str]] = None,
) -> Tuple[bool, List[str]]:
    """Verifies that specific ambient permissions are explicitly removed via tools:node='remove'."""
    if required_removals is None:
        required_removals = {
            "android.permission.CAMERA",
            "android.permission.RECORD_AUDIO",
            "com.google.android.gms.permission.AD_ID",
            "android.permission.ACCESS_ADSERVICES_AD_ID",
            "android.permission.ACCESS_FINE_LOCATION",
            "android.permission.ACCESS_COARSE_LOCATION",
        }

    root = parse_xml_file_or_string(content_or_path)
    removed_perms = set()
    for perm in root.findall("uses-permission"):
        name = perm.attrib.get(f"{{{ANDROID_NS}}}name")
        node_action = perm.attrib.get(f"{{{TOOLS_NS}}}node")
        if node_action == "remove" and name:
            removed_perms.add(name)

    missing = required_removals - removed_perms
    if missing:
        return False, [f"Missing tools:node='remove' for: {sorted(missing)}"]
    return True, [f"All {len(required_removals)} prohibited permissions explicitly removed"]


# ---------------------------------------------------------------------------
# Gradle Configuration Verification
# ---------------------------------------------------------------------------

def verify_gradle_sdk_versions(
    content_or_path: str | Path,
    expected_target: int,
    expected_compile: int,
    expected_min: int,
) -> Tuple[bool, Dict[str, Optional[int]]]:
    """Verifies targetSdk, compileSdk, and minSdk versions in a Gradle script."""
    text = strip_c_style_comments(read_file_or_string(content_or_path))

    # Patterns for Groovy & Kotlin DSL:
    # compileSdk = 36 or compileSdkVersion 36 or compileSdkVersion = 36
    compile_match = re.search(r"\bcompileSdk(?:Version)?\s*=?\s*(\d+)\b", text)
    target_match = re.search(r"\btargetSdk(?:Version)?\s*=?\s*(\d+)\b", text)
    min_match = re.search(r"\bminSdk(?:Version)?\s*=?\s*(\d+)\b", text)

    found_compile = int(compile_match.group(1)) if compile_match else None
    found_target = int(target_match.group(1)) if target_match else None
    found_min = int(min_match.group(1)) if min_match else None

    results = {
        "compileSdk": found_compile,
        "targetSdk": found_target,
        "minSdk": found_min,
    }

    ok = (
        found_compile == expected_compile
        and found_target == expected_target
        and found_min == expected_min
    )
    return ok, results


def verify_gradle_use_legacy_packaging_false(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies packaging.jniLibs.useLegacyPackaging = false is set in active (uncommented) Gradle code."""
    code = strip_c_style_comments(read_file_or_string(content_or_path))

    for match in re.finditer(r"\bjniLibs\s*\{", code):
        block = _extract_braced_block(code, match.end() - 1)
        if block is not None and re.search(r"\buseLegacyPackaging\s*=\s*false\b", block[0]):
            return True, "packaging.jniLibs.useLegacyPackaging = false verified"

    if re.search(r"\bjniLibs\.useLegacyPackaging\s*=\s*false\b", code):
        return True, "jniLibs.useLegacyPackaging = false verified"

    return False, "packaging.jniLibs.useLegacyPackaging = false is missing"


def verify_cargokit_gradle(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies Cargokit plugin build.gradle compileSdkVersion 36 and minSdkVersion 19."""
    text = strip_c_style_comments(read_file_or_string(content_or_path))
    compile_match = re.search(r"\bcompileSdkVersion\s+(\d+)\b", text)
    min_match = re.search(r"\bminSdkVersion\s+(\d+)\b", text)

    compile_val = int(compile_match.group(1)) if compile_match else None
    min_val = int(min_match.group(1)) if min_match else None

    if compile_val == 36 and min_val == 19:
        return True, "Cargokit compileSdkVersion 36 and minSdkVersion 19 verified"
    return False, f"Cargokit versions mismatch: compileSdkVersion={compile_val} (expected 36), minSdkVersion={min_val} (expected 19)"


# ---------------------------------------------------------------------------
# Material 3 & Inset Handling Verification
# ---------------------------------------------------------------------------

AURORA_TV_TOKENS = {
    "night": "0xFF140E33",
    "night2": "0xFF1E1648",
    "glow": "0xFFA68BFF",
    "paper": "0xFFF4F2FB",
}

AURORA_BRAND_TOKENS = {
    "paper": "0xFFF4F2FB",
    "ink": "0xFF22184F",
    "accent": "0xFF6D4AE0",
    "night": "0xFF140E33",
    "glow": "0xFFA68BFF",
    "mist": "0xFFE2DCF6",
    "muted": "0xFF463D72",
    "night2": "0xFF1E1648",
    "glowMuted": "0xFFB9B1E0",
}


def verify_tv_aurora_theme_integrity(content_or_path: str | Path) -> Tuple[bool, List[str]]:
    """Verifies TV enforces the high-contrast Aurora TV Dark palette without dynamic wallpaper extraction."""
    code = strip_c_style_comments(read_file_or_string(content_or_path))
    errors = []

    # Check that dynamicDarkColorScheme is NOT used for TV theme
    if "dynamicDarkColorScheme" in code or "dynamicLightColorScheme" in code:
        errors.append(
            "Android TV uses dynamic wallpaper extraction (dynamicDarkColorScheme/dynamicLightColorScheme); "
            "TV OS lacks Monet palette extraction"
        )

    # Check for Aurora TV dark palette color values (case insensitive)
    code_upper = code.upper()
    for token, hex_val in AURORA_TV_TOKENS.items():
        clean_hex = hex_val.replace("0XFF", "#").upper()
        raw_hex = hex_val.upper()
        if clean_hex not in code_upper and raw_hex not in code_upper:
            errors.append(f"Missing Aurora TV color token '{token}' ({hex_val})")

    if errors:
        return False, errors
    return True, ["Aurora TV high-contrast dark palette verified without dynamic color extraction"]


def verify_tv_overscan_padding(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies Android TV root layout specifies mandatory 5% overscan margin (24-48dp padding)."""
    code = strip_c_style_comments(read_file_or_string(content_or_path))
    match = re.search(r"padding\([^)]*(?:48\.dp|32\.dp|24\.dp)[^)]*\)", code)
    if match:
        return True, f"Found TV overscan safe padding: {match.group(0)}"
    return False, "Missing TV overscan safe padding (24-48dp)"


def verify_flutter_m3_theme_integrity(content_or_path: str | Path) -> Tuple[bool, List[str]]:
    """Verifies Flutter M3 Expressive theme tokens and settings."""
    code = strip_c_style_comments(read_file_or_string(content_or_path))
    errors = []

    if "useMaterial3: true" not in code:
        errors.append("Theme does not declare 'useMaterial3: true'")

    if "StyleVariant.material3Expressive" not in code:
        errors.append("Theme does not declare 'StyleVariant.material3Expressive'")

    for token, hex_val in AURORA_BRAND_TOKENS.items():
        if hex_val not in code:
            errors.append(f"Missing Brand token {token} ({hex_val})")

    if errors:
        return False, errors
    return True, ["Material 3 Expressive theme integrity verified"]


def verify_flutter_ime_insets_safe(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies a Flutter file does not double-pad viewPadding.bottom and viewInsets.bottom."""
    code = strip_c_style_comments(read_file_or_string(content_or_path))
    if re.search(r"viewPadding\.bottom\s*\+\s*[^\n;]*viewInsets\.bottom", code) or re.search(
        r"viewInsets\.bottom\s*\+\s*[^\n;]*viewPadding\.bottom", code
    ):
        return False, "Found double-padding anti-pattern (viewPadding.bottom + viewInsets.bottom)"
    return True, "No double-padding of keyboard insets detected"


def verify_flutter_ui_ime_insets_safe(ui_dir: Path) -> Tuple[bool, List[str]]:
    """Scans all `lib/ui/**/*.dart` files for IME inset double-padding; fails if directory is missing or empty."""
    if not ui_dir.is_dir():
        return False, [f"Missing Flutter UI directory: {ui_dir}"]
    dart_files = sorted(ui_dir.rglob("*.dart"))
    if not dart_files:
        return False, [f"No .dart files found under {ui_dir}"]

    violations: List[str] = []
    for dart_file in dart_files:
        ok, msg = verify_flutter_ime_insets_safe(dart_file)
        if not ok:
            rel = dart_file.relative_to(ui_dir)
            violations.append(f"{rel}: {msg}")

    if violations:
        return False, violations
    return True, [f"Scanned {len(dart_files)} Flutter UI files; no IME double-padding detected"]


def _statements_guarded_by_is_finishing(body: str, required_tokens: Tuple[str, ...]) -> bool:
    """Returns True when every required token in `body` is guarded by `isFinishing`."""
    # Pattern A: positive guard `if (isFinishing) { ... }` enclosing all required tokens,
    # with none of those tokens occurring outside guarded blocks.
    guarded_spans: List[Tuple[int, int]] = []
    for match in re.finditer(r"\bif\s*\(\s*isFinishing\s*\)\s*\{", body):
        block = _extract_braced_block(body, match.end() - 1)
        if block is not None:
            guarded_spans.append((match.start(), block[1] + 1))

    if guarded_spans:
        guarded_text = "\n".join(body[s:e] for s, e in guarded_spans)
        unguarded_parts: List[str] = []
        cursor = 0
        for s, e in guarded_spans:
            unguarded_parts.append(body[cursor:s])
            cursor = e
        unguarded_parts.append(body[cursor:])
        unguarded_text = "\n".join(unguarded_parts)

        if all(tok in guarded_text for tok in required_tokens) and all(
            tok not in unguarded_text for tok in required_tokens
        ):
            return True

    # Pattern B: early-return guard `if (!isFinishing) { ... return ... }` or `if (!isFinishing) return`
    # appearing strictly before every required token.
    early_match = re.search(r"\bif\s*\(\s*!\s*isFinishing\s*\)\s*(?:\{[^}]*\breturn\b[^}]*\}|\breturn\b)", body, re.DOTALL)
    if early_match:
        before = body[: early_match.start()]
        after = body[early_match.end() :]
        if all(tok not in before for tok in required_tokens) and all(
            tok in after for tok in required_tokens
        ):
            return True

    return False


def verify_lifecycle_teardown_guard(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies onDestroy() guards teardown with isFinishing and cleanUpFlutterEngine() does not bypass it."""
    code = strip_c_style_comments(read_file_or_string(content_or_path))

    on_destroy_body = _extract_kotlin_method_body(code, "onDestroy")
    if on_destroy_body is None:
        return False, "Missing override fun onDestroy() in activity"

    if "TransferJob.end" not in on_destroy_body or "copier.clearAll" not in on_destroy_body:
        return False, "onDestroy() missing TransferJob.end() or copier.clearAll() teardown"

    if not _statements_guarded_by_is_finishing(on_destroy_body, ("TransferJob.end", "copier.clearAll")):
        return (
            False,
            "onDestroy() does not guard TransferJob.end() and copier.clearAll() with isFinishing "
            "(risks killing jobs on configuration changes)",
        )

    cleanup_body = _extract_kotlin_method_body(code, "cleanUpFlutterEngine")
    if cleanup_body is not None:
        touches_transfer = [
            tok for tok in ("TransferJob.end", "TransferJob.onStop") if tok in cleanup_body
        ]
        if touches_transfer and not _statements_guarded_by_is_finishing(
            cleanup_body, tuple(touches_transfer)
        ):
            return (
                False,
                "cleanUpFlutterEngine() unconditionally calls TransferJob teardown without isFinishing guard",
            )

    return True, "onDestroy() properly guards TransferJob.end() and copier.clearAll() with isFinishing"


def verify_system_bar_contrast_enforcement(content_or_path: str | Path) -> Dict[str, bool]:
    """Verifies presence of systemStatusBarContrastEnforced: false and systemNavigationBarContrastEnforced: false."""
    code = strip_c_style_comments(read_file_or_string(content_or_path))
    return {
        "status_bar_contrast_disabled": bool(re.search(r"systemStatusBarContrastEnforced:\s*false", code)),
        "nav_bar_contrast_disabled": bool(re.search(r"systemNavigationBarContrastEnforced:\s*false", code)),
    }


def verify_standalone_cargo_16kb_page_size(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies that 16 KB ELF alignment link arguments are configured in Cargo config."""
    text = read_file_or_string(content_or_path)
    has_max = "max-page-size=16384" in text
    has_common = "common-page-size=16384" in text
    if has_max and has_common:
        return True, "16 KB ELF alignment (max-page-size=16384 and common-page-size=16384) verified"
    if has_max:
        return True, "16 KB ELF alignment (max-page-size=16384) verified"
    return False, "Missing 16 KB ELF page alignment flags"


# ---------------------------------------------------------------------------
# Workspace Audit Runner
# ---------------------------------------------------------------------------

def run_workspace_audit(repo_root: Optional[Path] = None) -> Dict[str, Dict[str, bool]]:
    """Runs a full audit of the project repository against all target modernization invariants.

    Missing files or directories are explicitly recorded as False (never silently skipped).
    """
    if repo_root is None:
        repo_root = REPO_ROOT

    tv_manifest = repo_root / "ui-android-tv/src/main/AndroidManifest.xml"
    m3_manifest = repo_root / "ui-m3-expressive/android/app/src/main/AndroidManifest.xml"
    tv_gradle = repo_root / "ui-android-tv/build.gradle.kts"
    m3_gradle = repo_root / "ui-m3-expressive/android/app/build.gradle.kts"
    cargokit_gradle = repo_root / "ui-m3-expressive/rust_builder/android/build.gradle"
    tv_main = repo_root / "ui-android-tv/src/main/kotlin/app/totaldrop/tv/MainActivity.kt"
    m3_main = repo_root / "ui-m3-expressive/android/app/src/main/kotlin/app/totaldrop/totaldrop/MainActivity.kt"
    m3_theme = repo_root / "ui-m3-expressive/lib/ui/core/theme.dart"
    m3_ui_dir = repo_root / "ui-m3-expressive/lib/ui"
    arm64_cargo = repo_root / "target-arm64-v8a/cargo-config.toml"
    x86_64_cargo = repo_root / "target-x86_64/cargo-config.toml"

    audit_results: Dict[str, Dict[str, bool]] = {
        "manifests": {},
        "gradle_and_tooling": {},
        "permissions": {},
        "material3_and_insets": {},
        "lifecycle_and_teardown": {},
    }

    # Manifests
    if m3_manifest.is_file():
        audit_results["manifests"]["m3_predictive_back"] = verify_manifest_predictive_back(m3_manifest)[0]
        audit_results["manifests"]["m3_supports_rtl"] = verify_manifest_supports_rtl(m3_manifest)[0]
        audit_results["manifests"]["m3_auto_verify_app_links"] = verify_manifest_app_links(m3_manifest)[0]
    else:
        audit_results["manifests"]["m3_predictive_back"] = False
        audit_results["manifests"]["m3_supports_rtl"] = False
        audit_results["manifests"]["m3_auto_verify_app_links"] = False

    if tv_manifest.is_file():
        audit_results["manifests"]["tv_predictive_back"] = verify_manifest_predictive_back(tv_manifest)[0]
        audit_results["manifests"]["tv_supports_rtl"] = verify_manifest_supports_rtl(tv_manifest)[0]
        audit_results["manifests"]["tv_auto_verify_app_links"] = verify_manifest_app_links(tv_manifest)[0]
    else:
        audit_results["manifests"]["tv_predictive_back"] = False
        audit_results["manifests"]["tv_supports_rtl"] = False
        audit_results["manifests"]["tv_auto_verify_app_links"] = False

    # Permissions
    if m3_manifest.is_file():
        audit_results["permissions"]["m3_zero_prohibited_permissions"] = (
            verify_manifest_prohibited_permissions(m3_manifest)[0]
        )
    else:
        audit_results["permissions"]["m3_zero_prohibited_permissions"] = False

    if tv_manifest.is_file():
        audit_results["permissions"]["tv_zero_prohibited_granted"] = (
            verify_manifest_prohibited_permissions(tv_manifest)[0]
        )
        audit_results["permissions"]["tv_explicit_removals"] = (
            verify_manifest_explicit_permission_removals(tv_manifest)[0]
        )
    else:
        audit_results["permissions"]["tv_zero_prohibited_granted"] = False
        audit_results["permissions"]["tv_explicit_removals"] = False

    # Gradle & Tooling
    if tv_gradle.is_file():
        audit_results["gradle_and_tooling"]["tv_sdk_versions_api36"] = verify_gradle_sdk_versions(
            tv_gradle, expected_target=36, expected_compile=36, expected_min=31
        )[0]
        audit_results["gradle_and_tooling"]["tv_uncompressed_jnilibs"] = (
            verify_gradle_use_legacy_packaging_false(tv_gradle)[0]
        )
    else:
        audit_results["gradle_and_tooling"]["tv_sdk_versions_api36"] = False
        audit_results["gradle_and_tooling"]["tv_uncompressed_jnilibs"] = False

    if m3_gradle.is_file():
        audit_results["gradle_and_tooling"]["m3_sdk_versions_api37"] = verify_gradle_sdk_versions(
            m3_gradle, expected_target=37, expected_compile=37, expected_min=35
        )[0]
        audit_results["gradle_and_tooling"]["m3_uncompressed_jnilibs"] = (
            verify_gradle_use_legacy_packaging_false(m3_gradle)[0]
        )
    else:
        audit_results["gradle_and_tooling"]["m3_sdk_versions_api37"] = False
        audit_results["gradle_and_tooling"]["m3_uncompressed_jnilibs"] = False

    audit_results["gradle_and_tooling"]["cargokit_sdk36"] = (
        verify_cargokit_gradle(cargokit_gradle)[0] if cargokit_gradle.is_file() else False
    )
    audit_results["gradle_and_tooling"]["arm64_16kb_page_size"] = (
        verify_standalone_cargo_16kb_page_size(arm64_cargo)[0] if arm64_cargo.is_file() else False
    )
    audit_results["gradle_and_tooling"]["x86_64_16kb_page_size"] = (
        verify_standalone_cargo_16kb_page_size(x86_64_cargo)[0] if x86_64_cargo.is_file() else False
    )

    # Lifecycle and Teardown
    audit_results["lifecycle_and_teardown"]["m3_ondestroy_is_finishing_guard"] = (
        verify_lifecycle_teardown_guard(m3_main)[0] if m3_main.is_file() else False
    )

    # Material 3 & Insets
    if tv_main.is_file():
        audit_results["material3_and_insets"]["tv_aurora_dark_palette_no_monet"] = (
            verify_tv_aurora_theme_integrity(tv_main)[0]
        )
        audit_results["material3_and_insets"]["tv_overscan_padding"] = (
            verify_tv_overscan_padding(tv_main)[0]
        )
    else:
        audit_results["material3_and_insets"]["tv_aurora_dark_palette_no_monet"] = False
        audit_results["material3_and_insets"]["tv_overscan_padding"] = False

    if m3_theme.is_file():
        contrast_info = verify_system_bar_contrast_enforcement(m3_theme)
        audit_results["material3_and_insets"]["m3_expressive_theme_tokens"] = (
            verify_flutter_m3_theme_integrity(m3_theme)[0]
        )
        audit_results["material3_and_insets"]["status_bar_contrast_disabled"] = contrast_info[
            "status_bar_contrast_disabled"
        ]
        audit_results["material3_and_insets"]["nav_bar_contrast_disabled"] = contrast_info[
            "nav_bar_contrast_disabled"
        ]
    else:
        audit_results["material3_and_insets"]["m3_expressive_theme_tokens"] = False
        audit_results["material3_and_insets"]["status_bar_contrast_disabled"] = False
        audit_results["material3_and_insets"]["nav_bar_contrast_disabled"] = False

    audit_results["material3_and_insets"]["flutter_ime_insets_safe"] = (
        verify_flutter_ui_ime_insets_safe(m3_ui_dir)[0]
    )

    return audit_results


def print_audit_report(results: Dict[str, Dict[str, bool]]) -> Tuple[int, int]:
    """Prints a formatted report of audit results, returning (passed_count, total_count)."""
    passed = 0
    total = 0
    print("=" * 70)
    print(" TOTALDROP ANDROID MODERNIZATION & INVARIANT AUDIT REPORT")
    print("=" * 70)

    for category, checks in results.items():
        print(f"\n[{category.upper()}]")
        for name, ok in checks.items():
            total += 1
            if ok:
                passed += 1
                status = "PASS"
            else:
                status = "FAIL"
            print(f"  - {name.ljust(38)} : {status}")

    print("\n" + "-" * 70)
    print(f"Summary: {passed}/{total} checks passing.")
    print("=" * 70)
    return passed, total


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Android Modernization Invariants")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with non-zero code if any invariant fails",
    )
    args = parser.parse_args()

    results = run_workspace_audit()
    passed, total = print_audit_report(results)

    if args.strict and (total == 0 or passed < total):
        print(f"error: strict check failed ({passed}/{total} passed)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

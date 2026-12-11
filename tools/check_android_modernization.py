#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Android Modernization, Material 3, Manifest, and Invariant Checker.

Verifies:
1. Manifest configurations:
   - Predictive back (`enableOnBackInvokedCallback="true"`)
   - RTL layout support (`supportsRtl="true"`)
   - Verified App Links (`autoVerify="true"` for https://totaldrop.app/r)
   - Zero ambient permissions (no camera/audio/ad IDs in totaldrop-android)
2. Gradle build configurations:
   - targetSdk and compileSdk versions (36 for TV, 37 for mobile)
   - minSdk preservation (31 for TV, 35 for mobile)
   - 16 KB page-aligned uncompressed jniLibs (`useLegacyPackaging = false`)
   - Cargokit compileSdkVersion 36, minSdkVersion 19
3. Material 3 and Insets handling:
   - TV Aurora dark palette tokens (Night #140E33, Night-2 #1E1648, Glow #A68BFF, Paper #F4F2FB)
   - Rejection of dynamic wallpaper extraction (dynamicDarkColorScheme) on Android TV
   - Flutter M3 Expressive theme tokens and useMaterial3 flag
   - TV 5% overscan padding (24-48dp)
   - Flutter IME inset handling avoiding double-padding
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
WORKSPACE_ROOT = REPO_ROOT.parent

ANDROID_NS = "http://schemas.android.com/apk/res/android"
TOOLS_NS = "http://schemas.android.com/tools"
NAMESPACES = {"android": ANDROID_NS, "tools": TOOLS_NS}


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
    text = read_file_or_string(content_or_path)

    # Patterns for Groovy & Kotlin DSL
    # compileSdk = 36 or compileSdkVersion 36 or compileSdkVersion = 36
    compile_match = re.search(r"compileSdk(?:Version)?\s*=?\s*(\d+)", text)
    target_match = re.search(r"targetSdk(?:Version)?\s*=?\s*(\d+)", text)
    min_match = re.search(r"minSdk(?:Version)?\s*=?\s*(\d+)", text)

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
    """Verifies packaging.jniLibs.useLegacyPackaging = false is set in Gradle script."""
    text = read_file_or_string(content_or_path)
    # Search for useLegacyPackaging = false
    pattern = r"jniLibs\s*\{[^}]*useLegacyPackaging\s*=\s*false[^}]*\}"
    if re.search(pattern, text, re.DOTALL):
        return True, "packaging.jniLibs.useLegacyPackaging = false verified"
    if "useLegacyPackaging = false" in text:
        return True, "useLegacyPackaging = false found"
    return False, "packaging.jniLibs.useLegacyPackaging = false is missing"


def verify_cargokit_gradle(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies Cargokit plugin build.gradle compileSdkVersion 36 and minSdkVersion 19."""
    text = read_file_or_string(content_or_path)
    compile_match = re.search(r"compileSdkVersion\s+(\d+)", text)
    min_match = re.search(r"minSdkVersion\s+(\d+)", text)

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
    text = read_file_or_string(content_or_path)
    errors = []

    # Check that dynamicDarkColorScheme is NOT used for TV theme
    if "dynamicDarkColorScheme" in text or "dynamicLightColorScheme" in text:
        errors.append("Android TV uses dynamic wallpaper extraction (dynamicDarkColorScheme/dynamicLightColorScheme); TV OS lacks Monet palette extraction")

    # Check for Aurora TV dark palette color values (case insensitive)
    text_upper = text.upper()
    for token, hex_val in AURORA_TV_TOKENS.items():
        clean_hex = hex_val.replace("0XFF", "#").upper()
        raw_hex = hex_val.upper()
        if clean_hex not in text_upper and raw_hex not in text_upper:
            errors.append(f"Missing Aurora TV color token '{token}' ({hex_val})")

    if errors:
        return False, errors
    return True, ["Aurora TV high-contrast dark palette verified without dynamic color extraction"]


def verify_tv_overscan_padding(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies Android TV root layout specifies mandatory 5% overscan margin (24-48dp padding)."""
    text = read_file_or_string(content_or_path)
    # Search for padding in range 24.dp - 48.dp
    match = re.search(r"padding\([^)]*(?:48\.dp|32\.dp|24\.dp)[^)]*\)", text)
    if match:
        return True, f"Found TV overscan safe padding: {match.group(0)}"
    return False, "Missing TV overscan safe padding (24-48dp)"


def verify_flutter_m3_theme_integrity(content_or_path: str | Path) -> Tuple[bool, List[str]]:
    """Verifies Flutter M3 Expressive theme tokens and settings."""
    text = read_file_or_string(content_or_path)
    errors = []

    if "useMaterial3: true" not in text:
        errors.append("Theme does not declare 'useMaterial3: true'")

    if "StyleVariant.material3Expressive" not in text:
        errors.append("Theme does not declare 'StyleVariant.material3Expressive'")

    for token, hex_val in AURORA_BRAND_TOKENS.items():
        if hex_val not in text:
            errors.append(f"Missing Brand token {token} ({hex_val})")

    if errors:
        return False, errors
    return True, ["Material 3 Expressive theme integrity verified"]


def verify_flutter_ime_insets_safe(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies Flutter layouts do not double-pad viewPadding.bottom and viewInsets.bottom."""
    text = read_file_or_string(content_or_path)
    # Anti-pattern: stacking viewPadding.bottom + viewInsets.bottom directly
    if re.search(r"viewPadding\.bottom\s*\+\s*.*viewInsets\.bottom", text) or re.search(
        r"viewInsets\.bottom\s*\+\s*.*viewPadding\.bottom", text
    ):
        return False, "Found double-padding anti-pattern (viewPadding.bottom + viewInsets.bottom)"
    return True, "No double-padding of keyboard insets detected"


def verify_lifecycle_teardown_guard(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies onDestroy() guards teardown with if (isFinishing) to avoid killing jobs on rotation."""
    text = read_file_or_string(content_or_path)
    pattern = r"override\s+fun\s+onDestroy\(\)\s*\{([^}]*)\}"
    match = re.search(pattern, text, re.DOTALL)
    if not match:
        return False, "Missing override fun onDestroy() in activity"
    body = match.group(1)
    if "isFinishing" not in body:
        return False, "onDestroy() does not guard teardown with isFinishing (risks killing jobs on configuration changes)"
    if "TransferJob.end" not in body or "copier.clearAll" not in body:
        return False, "onDestroy() missing TransferJob.end() or copier.clearAll() teardown"
    return True, "onDestroy() properly guards TransferJob.end() and copier.clearAll() with isFinishing"


def verify_system_bar_contrast_enforcement(content_or_path: str | Path) -> Dict[str, bool]:
    """Verifies presence of systemStatusBarContrastEnforced: false and systemNavigationBarContrastEnforced: false."""
    text = read_file_or_string(content_or_path)
    return {
        "status_bar_contrast_disabled": bool(re.search(r"systemStatusBarContrastEnforced:\s*false", text)),
        "nav_bar_contrast_disabled": bool(re.search(r"systemNavigationBarContrastEnforced:\s*false", text)),
    }


def verify_standalone_cargo_16kb_page_size(content_or_path: str | Path) -> Tuple[bool, str]:
    """Verifies that 16 KB ELF alignment link arguments are configured in Cargo config."""
    text = read_file_or_string(content_or_path)
    has_max = "max-page-size=16384" in text
    has_common = "common-page-size=16384" in text
    if has_max and has_common:
        return True, "16 KB ELF alignment (max-page-size=16384 and common-page-size=16384) verified"
    elif has_max:
        return True, "16 KB ELF alignment (max-page-size=16384) verified"
    return False, "Missing 16 KB ELF page alignment flags"


# ---------------------------------------------------------------------------
# Workspace Audit Runner
# ---------------------------------------------------------------------------

def run_workspace_audit(repo_root: Optional[Path] = None) -> Dict[str, Dict[str, bool]]:
    """Runs a full audit of the project repository against all target modernization invariants."""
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
    if m3_manifest.exists():
        ok_back, _ = verify_manifest_predictive_back(m3_manifest)
        ok_rtl, _ = verify_manifest_supports_rtl(m3_manifest)
        ok_link, _ = verify_manifest_app_links(m3_manifest)
        audit_results["manifests"]["m3_predictive_back"] = ok_back
        audit_results["manifests"]["m3_supports_rtl"] = ok_rtl
        audit_results["manifests"]["m3_auto_verify_app_links"] = ok_link

    if tv_manifest.exists():
        ok_rtl, _ = verify_manifest_supports_rtl(tv_manifest)
        ok_link, _ = verify_manifest_app_links(tv_manifest)
        audit_results["manifests"]["tv_supports_rtl"] = ok_rtl
        audit_results["manifests"]["tv_auto_verify_app_links"] = ok_link

    # Permissions
    if m3_manifest.exists():
        ok_m3_zero_cam, _ = verify_manifest_prohibited_permissions(m3_manifest)
        audit_results["permissions"]["m3_zero_prohibited_permissions"] = ok_m3_zero_cam

    if tv_manifest.exists():
        ok_tv_zero_cam, _ = verify_manifest_prohibited_permissions(tv_manifest)
        ok_tv_removals, _ = verify_manifest_explicit_permission_removals(tv_manifest)
        audit_results["permissions"]["tv_zero_prohibited_granted"] = ok_tv_zero_cam
        audit_results["permissions"]["tv_explicit_removals"] = ok_tv_removals

    # Gradle
    if tv_gradle.exists():
        ok_tv_sdk, _ = verify_gradle_sdk_versions(
            tv_gradle, expected_target=36, expected_compile=36, expected_min=31
        )
        ok_tv_pack, _ = verify_gradle_use_legacy_packaging_false(tv_gradle)
        audit_results["gradle_and_tooling"]["tv_sdk_versions_api36"] = ok_tv_sdk
        audit_results["gradle_and_tooling"]["tv_uncompressed_jnilibs"] = ok_tv_pack

    if m3_gradle.exists():
        ok_m3_sdk, _ = verify_gradle_sdk_versions(
            m3_gradle, expected_target=37, expected_compile=37, expected_min=35
        )
        ok_m3_pack, _ = verify_gradle_use_legacy_packaging_false(m3_gradle)
        audit_results["gradle_and_tooling"]["m3_sdk_versions_api37"] = ok_m3_sdk
        audit_results["gradle_and_tooling"]["m3_uncompressed_jnilibs"] = ok_m3_pack

    if cargokit_gradle.exists():
        ok_cargo, _ = verify_cargokit_gradle(cargokit_gradle)
        audit_results["gradle_and_tooling"]["cargokit_sdk36"] = ok_cargo

    if arm64_cargo.exists():
        ok_arm64, _ = verify_standalone_cargo_16kb_page_size(arm64_cargo)
        audit_results["gradle_and_tooling"]["arm64_16kb_page_size"] = ok_arm64

    if x86_64_cargo.exists():
        ok_x86_64, _ = verify_standalone_cargo_16kb_page_size(x86_64_cargo)
        audit_results["gradle_and_tooling"]["x86_64_16kb_page_size"] = ok_x86_64

    # Lifecycle and Teardown
    if m3_main.exists():
        ok_lifecycle, _ = verify_lifecycle_teardown_guard(m3_main)
        audit_results["lifecycle_and_teardown"]["m3_ondestroy_is_finishing_guard"] = ok_lifecycle

    # Material 3 & Insets
    if tv_main.exists():
        ok_tv_theme, _ = verify_tv_aurora_theme_integrity(tv_main)
        ok_tv_overscan, _ = verify_tv_overscan_padding(tv_main)
        audit_results["material3_and_insets"]["tv_aurora_dark_palette_no_monet"] = ok_tv_theme
        audit_results["material3_and_insets"]["tv_overscan_padding"] = ok_tv_overscan

    if m3_theme.exists():
        ok_m3_theme, _ = verify_flutter_m3_theme_integrity(m3_theme)
        ok_m3_insets, _ = verify_flutter_ime_insets_safe(m3_theme)
        contrast_info = verify_system_bar_contrast_enforcement(m3_theme)
        audit_results["material3_and_insets"]["m3_expressive_theme_tokens"] = ok_m3_theme
        audit_results["material3_and_insets"]["flutter_ime_insets_safe"] = ok_m3_insets
        audit_results["material3_and_insets"]["status_bar_contrast_disabled"] = contrast_info["status_bar_contrast_disabled"]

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
                status = "FAIL (Pending Modernization)"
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
    parser.add_argument(
        "--report",
        action="store_true",
        default=True,
        help="Print full audit report",
    )
    args = parser.parse_args()

    results = run_workspace_audit()
    passed, total = print_audit_report(results)

    if args.strict and passed < total:
        print(f"error: strict check failed ({passed}/{total} passed)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

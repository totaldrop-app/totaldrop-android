#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit and acceptance tests for Android Modernization, M3 UI, and Invariants."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from check_android_modernization import (
    REPO_ROOT,
    _extract_braced_block,
    run_workspace_audit,
    verify_cargokit_gradle,
    verify_flutter_ime_insets_safe,
    verify_flutter_m3_theme_integrity,
    verify_flutter_ui_ime_insets_safe,
    verify_gradle_sdk_versions,
    verify_gradle_use_legacy_packaging_false,
    verify_lifecycle_teardown_guard,
    verify_m3_manifest_permissions,
    verify_manifest_app_links,
    verify_manifest_explicit_permission_removals,
    verify_manifest_predictive_back,
    verify_manifest_prohibited_permissions,
    verify_manifest_supports_rtl,
    verify_standalone_cargo_16kb_page_size,
    verify_system_bar_contrast_enforcement,
    verify_tv_aurora_theme_integrity,
    verify_tv_overscan_padding,
)


class TestManifestConfigurations(unittest.TestCase):
    """Tests for AndroidManifest.xml verification rules."""

    def test_predictive_back_and_rtl_parser(self) -> None:
        valid_xml = """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
            <application
                android:enableOnBackInvokedCallback="true"
                android:supportsRtl="true" />
        </manifest>"""
        ok_back, _ = verify_manifest_predictive_back(valid_xml)
        self.assertTrue(ok_back)
        ok_rtl, _ = verify_manifest_supports_rtl(valid_xml)
        self.assertTrue(ok_rtl)

        invalid_xml = """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
            <application
                android:enableOnBackInvokedCallback="false"
                android:supportsRtl="false" />
        </manifest>"""
        ok_back, _ = verify_manifest_predictive_back(invalid_xml)
        self.assertFalse(ok_back)
        ok_rtl, _ = verify_manifest_supports_rtl(invalid_xml)
        self.assertFalse(ok_rtl)

    def test_app_links_verification(self) -> None:
        valid_filter = """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
            <application>
                <activity android:name=".MainActivity">
                    <intent-filter android:autoVerify="true">
                        <action android:name="android.intent.action.VIEW"/>
                        <category android:name="android.intent.category.DEFAULT"/>
                        <category android:name="android.intent.category.BROWSABLE"/>
                        <data android:scheme="https" android:host="totaldrop.app" android:path="/r"/>
                    </intent-filter>
                </activity>
            </application>
        </manifest>"""
        ok, msg = verify_manifest_app_links(valid_filter)
        self.assertTrue(ok, msg)

        # Missing autoVerify="true"
        invalid_filter = valid_filter.replace('android:autoVerify="true"', "")
        ok, msg = verify_manifest_app_links(invalid_filter)
        self.assertFalse(ok, "Should fail when autoVerify is missing")

    def test_live_m3_manifest(self) -> None:
        m3_manifest = REPO_ROOT / "ui-m3-expressive/android/app/src/main/AndroidManifest.xml"
        self.assertTrue(m3_manifest.is_file())
        ok_back, msg_back = verify_manifest_predictive_back(m3_manifest)
        self.assertTrue(ok_back, msg_back)
        ok_rtl, msg_rtl = verify_manifest_supports_rtl(m3_manifest)
        self.assertTrue(ok_rtl, msg_rtl)
        ok_link, msg_link = verify_manifest_app_links(m3_manifest)
        self.assertTrue(ok_link, msg_link)

    def test_live_tv_manifest(self) -> None:
        tv_manifest = REPO_ROOT / "ui-android-tv/src/main/AndroidManifest.xml"
        self.assertTrue(tv_manifest.is_file())
        ok_back, msg_back = verify_manifest_predictive_back(tv_manifest)
        self.assertTrue(ok_back, msg_back)
        ok_rtl, msg_rtl = verify_manifest_supports_rtl(tv_manifest)
        self.assertTrue(ok_rtl, msg_rtl)
        ok_link, msg_link = verify_manifest_app_links(tv_manifest)
        self.assertTrue(ok_link, msg_link)


class TestPermissionInvariants(unittest.TestCase):
    """Tests zero camera/audio/ad permissions in totaldrop-android."""

    def test_zero_ambient_permissions_enforced(self) -> None:
        clean_xml = """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
            <uses-permission android:name="android.permission.INTERNET"/>
            <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE"/>
        </manifest>"""
        ok, violations = verify_manifest_prohibited_permissions(clean_xml)
        self.assertTrue(ok, violations)

        dirty_xml = """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
            <uses-permission android:name="android.permission.CAMERA"/>
            <uses-permission android:name="com.google.android.gms.permission.AD_ID"/>
        </manifest>"""
        ok, violations = verify_manifest_prohibited_permissions(dirty_xml)
        self.assertFalse(ok)
        self.assertEqual(len(violations), 2)

    def test_live_m3_permission_posture(self) -> None:
        m3_manifest = REPO_ROOT / "ui-m3-expressive/android/app/src/main/AndroidManifest.xml"
        ok, violations = verify_m3_manifest_permissions(m3_manifest)
        self.assertTrue(ok, f"ui-m3-expressive violated M3 permission posture (ADR 0023): {violations}")

        missing_optional_feature = """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
            <uses-permission android:name="android.permission.CAMERA"/>
        </manifest>"""
        ok_bad, bad_violations = verify_m3_manifest_permissions(missing_optional_feature)
        self.assertFalse(ok_bad)
        self.assertEqual(len(bad_violations), 2)

        prohibited_with_camera = """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
            <uses-permission android:name="android.permission.CAMERA"/>
            <uses-permission android:name="android.permission.RECORD_AUDIO"/>
            <uses-permission-sdk-23 android:name="com.google.android.gms.permission.AD_ID"/>
            <uses-feature android:name="android.hardware.camera" android:required="false"/>
            <uses-feature android:name="android.hardware.camera.any" android:required="false"/>
        </manifest>"""
        ok_prohibited, _ = verify_m3_manifest_permissions(prohibited_with_camera)
        self.assertFalse(ok_prohibited)

    def test_live_tv_permission_posture(self) -> None:
        tv_manifest = REPO_ROOT / "ui-android-tv/src/main/AndroidManifest.xml"
        ok_prohibited, violations = verify_manifest_prohibited_permissions(tv_manifest)
        self.assertTrue(ok_prohibited, violations)
        ok_removals, msgs = verify_manifest_explicit_permission_removals(tv_manifest)
        self.assertTrue(ok_removals, msgs)


class TestGradleBuildConfigurations(unittest.TestCase):
    """Tests for build.gradle(.kts) targetSdk, compileSdk, minSdk, and packaging options."""

    def test_gradle_sdk_versions_checker(self) -> None:
        sample_gradle = """
        android {
            compileSdk = 36
            defaultConfig {
                minSdk = 31
                targetSdk = 36
            }
        }
        """
        ok, versions = verify_gradle_sdk_versions(
            sample_gradle, expected_target=36, expected_compile=36, expected_min=31
        )
        self.assertTrue(ok)
        self.assertEqual(versions["compileSdk"], 36)
        self.assertEqual(versions["targetSdk"], 36)
        self.assertEqual(versions["minSdk"], 31)

    def test_use_legacy_packaging_detection(self) -> None:
        valid_gradle = """
        packaging {
            jniLibs {
                useLegacyPackaging = false
            }
        }
        """
        ok, msg = verify_gradle_use_legacy_packaging_false(valid_gradle)
        self.assertTrue(ok, msg)

        invalid_gradle = """
        packaging {
            jniLibs {
                useLegacyPackaging = true
            }
        }
        """
        ok, _ = verify_gradle_use_legacy_packaging_false(invalid_gradle)
        self.assertFalse(ok)

    def test_use_legacy_packaging_ignores_comments(self) -> None:
        line_commented = """
        packaging {
            jniLibs {
                // useLegacyPackaging = false
                useLegacyPackaging = true
            }
        }
        """
        ok, _ = verify_gradle_use_legacy_packaging_false(line_commented)
        self.assertFalse(ok, "Commented-out line must not satisfy useLegacyPackaging = false")

        block_commented = """
        /*
        packaging {
            jniLibs {
                useLegacyPackaging = false
            }
        }
        */
        """
        ok, _ = verify_gradle_use_legacy_packaging_false(block_commented)
        self.assertFalse(ok, "Block-commented config must not satisfy useLegacyPackaging = false")

        nested_block_commented = """
        /* outer /* inner */ packaging { jniLibs { useLegacyPackaging = false } } */
        """
        ok, _ = verify_gradle_use_legacy_packaging_false(nested_block_commented)
        self.assertFalse(ok, "Nested Kotlin block comment must not satisfy useLegacyPackaging = false")

    def test_use_legacy_packaging_rejects_string_spoof_and_true_override(self) -> None:
        string_spoof = 'val fake = "jniLibs { useLegacyPackaging = false }"\n'
        ok, _ = verify_gradle_use_legacy_packaging_false(string_spoof)
        self.assertFalse(ok, "String literal must not satisfy useLegacyPackaging = false")

        overridden_to_true = """
        packaging {
            jniLibs {
                useLegacyPackaging = false
                useLegacyPackaging = true
            }
        }
        """
        ok, msg = verify_gradle_use_legacy_packaging_false(overridden_to_true)
        self.assertFalse(ok, "Active useLegacyPackaging = true override must be rejected")
        self.assertIn("true", msg)

        dotted_override = """
        packaging.jniLibs.useLegacyPackaging = false
        packaging.jniLibs.useLegacyPackaging = true
        """
        ok, _ = verify_gradle_use_legacy_packaging_false(dotted_override)
        self.assertFalse(ok, "Dotted useLegacyPackaging = true override must be rejected")

    def test_live_tv_gradle_modernization(self) -> None:
        tv_gradle = REPO_ROOT / "ui-android-tv/build.gradle.kts"
        ok_sdk, versions = verify_gradle_sdk_versions(
            tv_gradle, expected_target=36, expected_compile=36, expected_min=31
        )
        self.assertTrue(ok_sdk, f"TV SDK configuration unexpected: {versions}")
        ok_pack, msg_pack = verify_gradle_use_legacy_packaging_false(tv_gradle)
        self.assertTrue(ok_pack, msg_pack)

    def test_live_m3_gradle_modernization(self) -> None:
        m3_gradle = REPO_ROOT / "ui-m3-expressive/android/app/build.gradle.kts"
        ok_sdk, versions = verify_gradle_sdk_versions(
            m3_gradle, expected_target=37, expected_compile=37, expected_min=35
        )
        self.assertTrue(ok_sdk, f"M3 SDK configuration unexpected: {versions}")
        ok_pack, msg_pack = verify_gradle_use_legacy_packaging_false(m3_gradle)
        self.assertTrue(ok_pack, msg_pack)

    def test_live_cargokit_gradle(self) -> None:
        cargokit_gradle = REPO_ROOT / "ui-m3-expressive/rust_builder/android/build.gradle"
        ok, msg = verify_cargokit_gradle(cargokit_gradle)
        self.assertTrue(ok, msg)


class TestMaterial3AndInsetsInvariants(unittest.TestCase):
    """Tests Material 3 theme integrity, overscan padding, and inset handling."""

    def test_aurora_tv_palette_verification(self) -> None:
        valid_tv_theme = """
        val CanvasBackground = Color(0xFF140E33) // Night
        val SurfaceCards = Color(0xFF1E1648)     // Night-2
        val FocusGlow = Color(0xFFA68BFF)        // Glow
        val PrimaryText = Color(0xFFF4F2FB)      // Paper
        """
        ok, msgs = verify_tv_aurora_theme_integrity(valid_tv_theme)
        self.assertTrue(ok, msgs)

        dynamic_monet_tv = """
        val dyn = dynamicDarkColorScheme(context)
        val CanvasBackground = Color(0xFF140E33)
        val SurfaceCards = Color(0xFF1E1648)
        val FocusGlow = Color(0xFFA68BFF)
        val PrimaryText = Color(0xFFF4F2FB)
        """
        ok, msgs = verify_tv_aurora_theme_integrity(dynamic_monet_tv)
        self.assertFalse(ok, "Should reject dynamicDarkColorScheme on Android TV")

    def test_live_tv_overscan_padding(self) -> None:
        tv_main = REPO_ROOT / "ui-android-tv/src/main/kotlin/app/totaldrop/tv/MainActivity.kt"
        ok, msg = verify_tv_overscan_padding(tv_main)
        self.assertTrue(ok, msg)

    def test_live_flutter_m3_theme_integrity(self) -> None:
        m3_theme = REPO_ROOT / "ui-m3-expressive/lib/ui/core/theme.dart"
        ok, msgs = verify_flutter_m3_theme_integrity(m3_theme)
        self.assertTrue(ok, msgs)

    def test_flutter_ui_ime_insets_multi_file_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing_dir = root / "does_not_exist"
            ok, msgs = verify_flutter_ui_ime_insets_safe(missing_dir)
            self.assertFalse(ok)
            self.assertIn("Missing Flutter UI directory", msgs[0])

            empty_dir = root / "empty_ui"
            empty_dir.mkdir()
            ok, msgs = verify_flutter_ui_ime_insets_safe(empty_dir)
            self.assertFalse(ok)
            self.assertIn("No .dart files", msgs[0])

            ui_dir = root / "ui"
            (ui_dir / "core").mkdir(parents=True)
            (ui_dir / "send").mkdir(parents=True)
            (ui_dir / "core" / "theme.dart").write_text("const ok = true;\n", encoding="utf-8")
            (ui_dir / "send" / "bad_view.dart").write_text(
                "final pad = MediaQuery.of(c).viewPadding.bottom + MediaQuery.of(c).viewInsets.bottom;\n",
                encoding="utf-8",
            )
            ok, violations = verify_flutter_ui_ime_insets_safe(ui_dir)
            self.assertFalse(ok, "Must detect double-padding inside nested lib/ui/**/*.dart files")
            self.assertTrue(any("bad_view.dart" in v for v in violations))

            (ui_dir / "send" / "bad_view.dart").write_text(
                "// viewPadding.bottom + viewInsets.bottom is forbidden\nfinal pad = 16.0;\n",
                encoding="utf-8",
            )
            ok, msgs = verify_flutter_ui_ime_insets_safe(ui_dir)
            self.assertTrue(ok, msgs)

            # Nested directory checks for modern viewPaddingOf + viewInsetsOf,
            # multi-line legacy addition, and Scaffold + viewInsetsOf double-padding.
            nested_dir = ui_dir / "nested"
            nested_dir.mkdir(parents=True)
            deep_view = nested_dir / "deep_view.dart"

            bad_patterns = [
                (
                    "Scaffold explicit resizeToAvoidBottomInset: true + viewInsetsOf",
                    """
                    Widget build(BuildContext context) {
                      return Scaffold(
                        resizeToAvoidBottomInset: true,
                        body: Padding(
                          padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
                          child: const SizedBox.shrink(),
                        ),
                      );
                    }
                    """,
                ),
                (
                    "Default Scaffold + viewInsetsOf",
                    """
                    Widget build(BuildContext context) {
                      return Scaffold(
                        body: Padding(
                          padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
                          child: const SizedBox.shrink(),
                        ),
                      );
                    }
                    """,
                ),
                (
                    "viewPaddingOf + viewInsetsOf",
                    "final b = MediaQuery.viewPaddingOf(context).bottom + MediaQuery.viewInsetsOf(context).bottom;\n",
                ),
                (
                    "viewInsetsOf + viewPaddingOf",
                    "final b = MediaQuery.viewInsetsOf(context).bottom + MediaQuery.viewPaddingOf(context).bottom;\n",
                ),
                (
                    "Multi-line viewPadding.bottom + viewInsets.bottom",
                    """
                    final b = MediaQuery.of(context).viewPadding.bottom +
                        MediaQuery.of(context)
                            .viewInsets
                            .bottom;
                    """,
                ),
            ]

            for label, snippet in bad_patterns:
                deep_view.write_text(snippet, encoding="utf-8")
                ok_single, _ = verify_flutter_ime_insets_safe(deep_view)
                self.assertFalse(ok_single, f"verify_flutter_ime_insets_safe missed: {label}")
                ok_dir, violations = verify_flutter_ui_ime_insets_safe(ui_dir)
                self.assertFalse(ok_dir, f"verify_flutter_ui_ime_insets_safe missed: {label}")
                self.assertTrue(
                    any("deep_view.dart" in v for v in violations),
                    f"Expected deep_view.dart in violations for {label}, got {violations}",
                )

            # Safe pattern: Scaffold with resizeToAvoidBottomInset: false + manual viewInsetsOf
            deep_view.write_text(
                """
                Widget build(BuildContext context) {
                  return Scaffold(
                    resizeToAvoidBottomInset: false,
                    body: Padding(
                      padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
                      child: const SizedBox.shrink(),
                    ),
                  );
                }
                """,
                encoding="utf-8",
            )
            ok, msgs = verify_flutter_ui_ime_insets_safe(ui_dir)
            self.assertTrue(ok, f"Safe resizeToAvoidBottomInset: false pattern should pass, got: {msgs}")

    def test_live_flutter_ime_insets(self) -> None:
        m3_ui_dir = REPO_ROOT / "ui-m3-expressive/lib/ui"
        ok, msgs = verify_flutter_ui_ime_insets_safe(m3_ui_dir)
        self.assertTrue(ok, msgs)

        m3_theme = REPO_ROOT / "ui-m3-expressive/lib/ui/core/theme.dart"
        ok, msg = verify_flutter_ime_insets_safe(m3_theme)
        self.assertTrue(ok, msg)

    def test_flutter_ime_insets_detects_maybe_view_insets_of_with_scaffold(self) -> None:
        unguarded = """
        Widget build(BuildContext context) {
          final kb = MediaQuery.maybeViewInsetsOf(context)?.bottom ?? 0.0;
          return Scaffold(
            body: Padding(
              padding: EdgeInsets.only(bottom: kb),
              child: const Text('input'),
            ),
          );
        }
        """
        ok, msg = verify_flutter_ime_insets_safe(unguarded)
        self.assertFalse(ok, f"Expected failure for unguarded Scaffold + maybeViewInsetsOf, got: {msg}")

        guarded = """
        Widget build(BuildContext context) {
          final kb = MediaQuery.maybeViewInsetsOf(context)?.bottom ?? 0.0;
          return Scaffold(
            resizeToAvoidBottomInset: false,
            body: Padding(
              padding: EdgeInsets.only(bottom: kb),
              child: const Text('input'),
            ),
          );
        }
        """
        ok, msg = verify_flutter_ime_insets_safe(guarded)
        self.assertTrue(ok, f"Expected pass for guarded Scaffold + maybeViewInsetsOf, got: {msg}")

    def test_flutter_ime_insets_detects_maybe_of_view_insets_with_scaffold(self) -> None:
        unguarded = """
        Widget build(BuildContext context) {
          final insets = MediaQuery.maybeOf(context)?.viewInsets ?? EdgeInsets.zero;
          return Scaffold(
            body: Padding(
              padding: EdgeInsets.only(bottom: insets.bottom),
              child: const Text('input'),
            ),
          );
        }
        """
        ok, msg = verify_flutter_ime_insets_safe(unguarded)
        self.assertFalse(ok, f"Expected failure for unguarded Scaffold + maybeOf(context)?.viewInsets, got: {msg}")

        guarded = """
        Widget build(BuildContext context) {
          final insets = MediaQuery.maybeOf(context)?.viewInsets ?? EdgeInsets.zero;
          return Scaffold(
            resizeToAvoidBottomInset: false,
            body: Padding(
              padding: EdgeInsets.only(bottom: insets.bottom),
              child: const Text('input'),
            ),
          );
        }
        """
        ok, msg = verify_flutter_ime_insets_safe(guarded)
        self.assertTrue(ok, f"Expected pass for guarded Scaffold + maybeOf(context)?.viewInsets, got: {msg}")

    def test_flutter_ime_insets_detects_dart3_null_unwrapped_additive_expressions(self) -> None:
        additive_cases = [
            (
                "maybeViewPaddingOf + maybeViewInsetsOf",
                """
                Widget build(BuildContext context) {
                  final bottom = (MediaQuery.maybeViewPaddingOf(context)?.bottom ?? 0.0) +
                      (MediaQuery.maybeViewInsetsOf(context)?.bottom ?? 0.0);
                  return Scaffold(
                    resizeToAvoidBottomInset: false,
                    body: Padding(padding: EdgeInsets.only(bottom: bottom), child: const Text('input')),
                  );
                }
                """,
            ),
            (
                "maybeViewInsetsOf + maybeViewPaddingOf reversed",
                """
                Widget build(BuildContext context) {
                  final bottom = (MediaQuery.maybeViewInsetsOf(context)?.bottom ?? 0.0) +
                      (MediaQuery.maybeViewPaddingOf(context)?.bottom ?? 0.0);
                  return Scaffold(
                    resizeToAvoidBottomInset: false,
                    body: Padding(padding: EdgeInsets.only(bottom: bottom), child: const Text('input')),
                  );
                }
                """,
            ),
            (
                "mixed nullable maybeViewPaddingOf + non-nullable viewInsetsOf",
                """
                Widget build(BuildContext context) {
                  final bottom = (MediaQuery.maybeViewPaddingOf(context)?.bottom ?? 0.0) +
                      MediaQuery.viewInsetsOf(context).bottom;
                  return Scaffold(
                    resizeToAvoidBottomInset: false,
                    body: Padding(padding: EdgeInsets.only(bottom: bottom), child: const Text('input')),
                  );
                }
                """,
            ),
            (
                "maybeOf viewPadding.bottom + maybeOf viewInsets.bottom",
                """
                Widget build(BuildContext context) {
                  final bottom = (MediaQuery.maybeOf(context)?.viewPadding.bottom ?? 0.0) +
                      (MediaQuery.maybeOf(context)?.viewInsets.bottom ?? 0.0);
                  return Scaffold(
                    resizeToAvoidBottomInset: false,
                    body: Padding(padding: EdgeInsets.only(bottom: bottom), child: const Text('input')),
                  );
                }
                """,
            ),
        ]
        for label, snippet in additive_cases:
            ok, msg = verify_flutter_ime_insets_safe(snippet)
            self.assertFalse(ok, f"Expected additive double-padding failure for {label}, got: {msg}")
            self.assertIn("additive", msg.lower())

    def test_flutter_ime_insets_detects_null_assertion_operator(self) -> None:
        bang_additive = """
        Widget build(BuildContext context) {
          final bottom = MediaQuery.maybeViewPaddingOf(context)!.bottom +
              MediaQuery.maybeViewInsetsOf(context)!.bottom;
          return Scaffold(
            resizeToAvoidBottomInset: false,
            body: Padding(padding: EdgeInsets.only(bottom: bottom), child: const Text('input')),
          );
        }
        """
        ok, msg = verify_flutter_ime_insets_safe(bang_additive)
        self.assertFalse(ok, f"Expected failure for null-assertion additive insets, got: {msg}")
        self.assertIn("additive", msg.lower())

        bang_bottom_additive = """
        Widget build(BuildContext context) {
          final bottom = MediaQuery.maybeViewPaddingOf(context)?.bottom! +
              MediaQuery.maybeViewInsetsOf(context)?.bottom!;
          return Scaffold(
            resizeToAvoidBottomInset: false,
            body: Padding(padding: EdgeInsets.only(bottom: bottom), child: const Text('input')),
          );
        }
        """
        ok, msg = verify_flutter_ime_insets_safe(bang_bottom_additive)
        self.assertFalse(ok, f"Expected failure for .bottom! additive insets, got: {msg}")

        bang_maybe_of_scaffold = """
        Widget build(BuildContext context) {
          final insets = MediaQuery.maybeOf(context)!.viewInsets;
          return Scaffold(
            body: Padding(padding: EdgeInsets.only(bottom: insets.bottom), child: const Text('input')),
          );
        }
        """
        ok, msg = verify_flutter_ime_insets_safe(bang_maybe_of_scaffold)
        self.assertFalse(ok, f"Expected failure for unguarded Scaffold + maybeOf(context)!.viewInsets, got: {msg}")
        self.assertIn("Scaffold", msg)

    def test_flutter_ime_insets_allows_safe_non_additive_nullable_controls(self) -> None:
        safe_cases = [
            (
                "EdgeInsets.only separate named arguments",
                """
                Widget build(BuildContext context) {
                  return Scaffold(
                    resizeToAvoidBottomInset: false,
                    body: Padding(
                      padding: EdgeInsets.only(
                        top: MediaQuery.maybeViewPaddingOf(context)?.bottom ?? 0.0,
                        bottom: 8 + (MediaQuery.maybeViewInsetsOf(context)?.bottom ?? 0.0),
                      ),
                      child: const Text('input'),
                    ),
                  );
                }
                """,
            ),
            (
                "math.max non-additive inset selection",
                """
                Widget build(BuildContext context) {
                  final bottom = math.max(
                    MediaQuery.maybeViewPaddingOf(context)?.bottom ?? 0.0,
                    MediaQuery.maybeViewInsetsOf(context)?.bottom ?? 0.0,
                  );
                  return Scaffold(
                    resizeToAvoidBottomInset: false,
                    body: Padding(padding: EdgeInsets.only(bottom: bottom), child: const Text('input')),
                  );
                }
                """,
            ),
            (
                "separate statements",
                """
                Widget build(BuildContext context) {
                  final nav = MediaQuery.maybeViewPaddingOf(context)?.bottom ?? 0.0;
                  final ime = 8.0 + (MediaQuery.maybeViewInsetsOf(context)?.bottom ?? 0.0);
                  return Scaffold(
                    resizeToAvoidBottomInset: false,
                    body: Column(children: [SizedBox(height: nav), SizedBox(height: ime)]),
                  );
                }
                """,
            ),
        ]
        for label, snippet in safe_cases:
            ok, msg = verify_flutter_ime_insets_safe(snippet)
            self.assertTrue(ok, f"Expected PASS for safe non-additive case ({label}), got: {msg}")


class TestLifecycleAndPredictiveBackBoundary(unittest.TestCase):
    """Probes edge cases for predictive back cancellation and onDestroy teardown."""

    def test_lifecycle_teardown_guard_with_isFinishing(self) -> None:
        valid_activity = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (isFinishing) {
                    TransferJob.onStop = null
                    TransferJob.end(this)
                    copier.clearAll()
                }
                super.onDestroy()
            }

            override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
                launches.detach()
                super.cleanUpFlutterEngine(flutterEngine)
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(valid_activity)
        self.assertTrue(ok, msg)

    def test_lifecycle_teardown_guard_early_return_and_nested_braces(self) -> None:
        early_return_activity = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (!isFinishing) {
                    if (debug) {
                        println("preserving active transfer")
                    }
                    super.onDestroy()
                    return
                }
                TransferJob.onStop = null
                TransferJob.end(this)
                copier.clearAll()
                super.onDestroy()
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(early_return_activity)
        self.assertTrue(ok, msg)

        inline_nested_early_return = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (!isFinishing) { if (debug) { log("keep") }; return }
                TransferJob.end(this)
                copier.clearAll()
                super.onDestroy()
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(inline_nested_early_return)
        self.assertTrue(ok, msg)

    def test_lifecycle_teardown_rejects_conditional_return_in_early_guard(self) -> None:
        conditional_inline = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (!isFinishing) {
                    if (false) return
                }
                TransferJob.end(this)
                copier.clearAll()
                super.onDestroy()
            }
        }
        """
        ok, _ = verify_lifecycle_teardown_guard(conditional_inline)
        self.assertFalse(ok, "Conditional `if (false) return` inside `if (!isFinishing)` must be rejected")

        conditional_multiline = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (!isFinishing) {
                    if (false)
                        return
                }
                TransferJob.end(this)
                copier.clearAll()
                super.onDestroy()
            }
        }
        """
        ok, _ = verify_lifecycle_teardown_guard(conditional_multiline)
        self.assertFalse(ok, "Multi-line conditional return inside `if (!isFinishing)` must be rejected")

        conditional_braced = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (!isFinishing) {
                    if (false) {
                        return
                    }
                }
                TransferJob.end(this)
                copier.clearAll()
                super.onDestroy()
            }
        }
        """
        ok, _ = verify_lifecycle_teardown_guard(conditional_braced)
        self.assertFalse(ok, "Nested braced conditional return inside `if (!isFinishing)` must be rejected")

    def test_lifecycle_teardown_handles_triple_quoted_kotlin_strings(self) -> None:
        sample = 'val a = { val msg = """hello " } world"""; ok }'
        block = _extract_braced_block(sample, sample.index("{"))
        self.assertIsNotNone(block)
        assert block is not None
        self.assertIn("ok", block[0])

        triple_quoted_activity = '''
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                val msg = """hello " } world"""
                if (isFinishing) {
                    TransferJob.end(this)
                    copier.clearAll()
                }
                super.onDestroy()
            }
        }
        '''
        ok, msg = verify_lifecycle_teardown_guard(triple_quoted_activity)
        self.assertTrue(ok, f"Triple-quoted string inside onDestroy() should parse cleanly: {msg}")

    def test_lifecycle_teardown_rejects_unguarded_destruction(self) -> None:
        unguarded_activity = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                TransferJob.onStop = null
                TransferJob.end(this)
                copier.clearAll()
                super.onDestroy()
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(unguarded_activity)
        self.assertFalse(ok)
        self.assertIn("isFinishing", msg)

    def test_lifecycle_teardown_rejects_commented_guard(self) -> None:
        commented_guard_activity = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                // if (isFinishing) {
                TransferJob.onStop = null
                TransferJob.end(this)
                copier.clearAll()
                // }
                super.onDestroy()
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(commented_guard_activity)
        self.assertFalse(ok, "Commented-out isFinishing guard must be rejected")
        self.assertIn("isFinishing", msg)

        nested_comment_guard_activity = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                /* outer /* inner */ if (isFinishing) { */
                TransferJob.end(this)
                copier.clearAll()
                /* } */
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(nested_comment_guard_activity)
        self.assertFalse(ok, "Nested-commented isFinishing guard must be rejected")
        self.assertIn("isFinishing", msg)

    def test_lifecycle_teardown_rejects_unguarded_cleanup_flutter_engine(self) -> None:
        bypassed_transfer_end = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (isFinishing) {
                    TransferJob.onStop = null
                    TransferJob.end(this)
                    copier.clearAll()
                }
                super.onDestroy()
            }

            override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
                launches.detach()
                TransferJob.onStop = null
                TransferJob.end(this)
                super.cleanUpFlutterEngine(flutterEngine)
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(bypassed_transfer_end)
        self.assertFalse(ok, "Unconditional TransferJob.end in cleanUpFlutterEngine must be rejected")
        self.assertIn("cleanUpFlutterEngine", msg)

        bypassed_copier_clear = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (isFinishing) {
                    TransferJob.onStop = null
                    TransferJob.end(this)
                    copier.clearAll()
                }
                super.onDestroy()
            }

            override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
                launches.detach()
                copier.clearAll()
                super.cleanUpFlutterEngine(flutterEngine)
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(bypassed_copier_clear)
        self.assertFalse(ok, "Unconditional copier.clearAll in cleanUpFlutterEngine must be rejected")
        self.assertIn("cleanUpFlutterEngine", msg)

        valid_onstop_detach = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (isFinishing) {
                    if (TransferJob.onStop === transferStop) TransferJob.onStop = null
                    transferStop = null
                    TransferJob.end(this)
                    copier.clearAll()
                }
                super.onDestroy()
            }

            override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
                launches.detach()
                if (TransferJob.onStop === transferStop) TransferJob.onStop = null
                transferStop = null
                super.cleanUpFlutterEngine(flutterEngine)
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(valid_onstop_detach)
        self.assertTrue(ok, f"Detaching TransferJob.onStop in cleanUpFlutterEngine must be allowed: {msg}")

    def test_lifecycle_teardown_rejects_missing_cleanups(self) -> None:
        partial_activity = """
        class MainActivity : FlutterActivity() {
            override fun onDestroy() {
                if (isFinishing) {
                    TransferJob.end(this)
                }
                super.onDestroy()
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(partial_activity)
        self.assertFalse(ok)
        self.assertIn("copier.clearAll", msg)

    def test_lifecycle_teardown_guards_on_create_clear_all(self) -> None:
        unguarded_on_create = """
        class MainActivity : FlutterActivity() {
            override fun onCreate(savedInstanceState: Bundle?) {
                super.onCreate(savedInstanceState)
                copier.clearAll()
                if (savedInstanceState == null) take(intent)
            }
            override fun onDestroy() {
                if (isFinishing) {
                    TransferJob.end(this)
                    copier.clearAll()
                }
                super.onDestroy()
            }
        }
        """
        ok, msg = verify_lifecycle_teardown_guard(unguarded_on_create)
        self.assertFalse(ok, "Unconditional copier.clearAll() in onCreate must be rejected")
        self.assertIn("onCreate", msg)

        single_stmt_spoof = """
        class MainActivity : FlutterActivity() {
            override fun onCreate(savedInstanceState: Bundle?) {
                super.onCreate(savedInstanceState)
                if (savedInstanceState == null) take(intent); copier.clearAll()
            }
            override fun onDestroy() {
                if (isFinishing) {
                    TransferJob.end(this)
                    copier.clearAll()
                }
                super.onDestroy()
            }
        }
        """
        ok_spoof, _ = verify_lifecycle_teardown_guard(single_stmt_spoof)
        self.assertFalse(ok_spoof, "copier.clearAll() after semicolon must not be treated as guarded")

        guarded_on_create = """
        class MainActivity : FlutterActivity() {
            override fun onCreate(savedInstanceState: Bundle?) {
                super.onCreate(savedInstanceState)
                if (savedInstanceState == null) {
                    copier.clearAll()
                    take(intent)
                }
            }
            override fun onDestroy() {
                if (isFinishing) {
                    TransferJob.end(this)
                    copier.clearAll()
                }
                super.onDestroy()
            }
        }
        """
        ok_valid, valid_msg = verify_lifecycle_teardown_guard(guarded_on_create)
        self.assertTrue(ok_valid, valid_msg)

        single_guarded = """
        class MainActivity : FlutterActivity() {
            override fun onCreate(savedInstanceState: Bundle?) {
                super.onCreate(savedInstanceState)
                if (savedInstanceState == null) copier.clearAll()
            }
            override fun onDestroy() {
                if (isFinishing) {
                    TransferJob.end(this)
                    copier.clearAll()
                }
                super.onDestroy()
            }
        }
        """
        ok_single, single_msg = verify_lifecycle_teardown_guard(single_guarded)
        self.assertTrue(ok_single, single_msg)

    def test_live_m3_main_activity_lifecycle_teardown(self) -> None:
        m3_main = REPO_ROOT / "ui-m3-expressive/android/app/src/main/kotlin/app/totaldrop/totaldrop/MainActivity.kt"
        self.assertTrue(m3_main.is_file())
        ok, msg = verify_lifecycle_teardown_guard(m3_main)
        self.assertTrue(ok, f"M3 MainActivity failed lifecycle teardown guard check: {msg}")


class Test16KbAlignmentBoundary(unittest.TestCase):
    """Probes 16 KB ELF segment alignment across standalone cargo targets and scripts."""

    def test_cargo_config_rejects_toml_comment_spoofing(self) -> None:
        commented_toml = """
        [target.aarch64-linux-android]
        # rustflags = ["-C", "link-arg=-Wl,-z,max-page-size=16384", "-C", "link-arg=-Wl,-z,common-page-size=16384"]
        """
        ok, _ = verify_standalone_cargo_16kb_page_size(commented_toml)
        self.assertFalse(ok, "TOML # comment must not satisfy 16 KB ELF alignment check")

        active_with_inline_comment = """
        [target.aarch64-linux-android]
        rustflags = [
            "-C", "link-arg=-Wl,-z,max-page-size=16384", # 16 KB max page size
            "-C", "link-arg=-Wl,-z,common-page-size=16384", # 16 KB common page size
        ]
        """
        ok, msg = verify_standalone_cargo_16kb_page_size(active_with_inline_comment)
        self.assertTrue(ok, msg)

    def test_standalone_arm64_cargo_config_16kb(self) -> None:
        cargo_cfg = REPO_ROOT / "target-arm64-v8a/cargo-config.toml"
        self.assertTrue(cargo_cfg.is_file())
        ok, msg = verify_standalone_cargo_16kb_page_size(cargo_cfg)
        self.assertTrue(ok, msg)

    def test_standalone_x86_64_cargo_config_16kb(self) -> None:
        cargo_cfg = REPO_ROOT / "target-x86_64/cargo-config.toml"
        self.assertTrue(cargo_cfg.is_file())
        ok, msg = verify_standalone_cargo_16kb_page_size(cargo_cfg)
        self.assertTrue(ok, msg)

    def test_standalone_build_scripts_16kb_assertions(self) -> None:
        arm64_sh = REPO_ROOT / "target-arm64-v8a/build-arm64-v8a.sh"
        x86_64_sh = REPO_ROOT / "target-x86_64/build-x86_64.sh"
        self.assertIn("max-page-size=16384", arm64_sh.read_text(encoding="utf-8"))
        self.assertIn("max-page-size=16384", x86_64_sh.read_text(encoding="utf-8"))
        self.assertIn("common-page-size=16384", arm64_sh.read_text(encoding="utf-8"))
        self.assertIn("common-page-size=16384", x86_64_sh.read_text(encoding="utf-8"))


class TestSystemBarContrastBoundary(unittest.TestCase):
    """Probes system bar contrast enforcement flags for edge-to-edge layout."""

    def test_status_and_nav_bar_contrast_enforcement_disabled(self) -> None:
        m3_theme = REPO_ROOT / "ui-m3-expressive/lib/ui/core/theme.dart"
        info = verify_system_bar_contrast_enforcement(m3_theme)
        self.assertTrue(
            info["status_bar_contrast_disabled"],
            "systemStatusBarContrastEnforced: false must be configured for edge-to-edge status bar",
        )
        self.assertTrue(
            info["nav_bar_contrast_disabled"],
            "systemNavigationBarContrastEnforced: false must be configured for edge-to-edge nav bar",
        )

    def test_contrast_enforcement_ignores_comments(self) -> None:
        commented_only = """
        // systemStatusBarContrastEnforced: false,
        /* systemNavigationBarContrastEnforced: false, */
        """
        info = verify_system_bar_contrast_enforcement(commented_only)
        self.assertFalse(info["status_bar_contrast_disabled"])
        self.assertFalse(info["nav_bar_contrast_disabled"])


class TestWorkspaceAuditCompleteness(unittest.TestCase):
    """Verifies run_workspace_audit never silently skips missing files and passes cleanly on REPO_ROOT."""

    def test_missing_files_explicitly_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            results = run_workspace_audit(Path(tmp))
            all_checks = {
                f"{cat}.{name}": ok
                for cat, checks in results.items()
                for name, ok in checks.items()
            }
            self.assertGreaterEqual(len(all_checks), 23)
            self.assertIn("manifests.tv_predictive_back", all_checks)
            self.assertIn("material3_and_insets.nav_bar_contrast_disabled", all_checks)
            self.assertIn("material3_and_insets.flutter_ime_insets_safe", all_checks)
            self.assertTrue(
                all(ok is False for ok in all_checks.values()),
                f"Every check must fail when repo files are missing, got: {all_checks}",
            )

    def test_live_workspace_audit_all_pass(self) -> None:
        results = run_workspace_audit(REPO_ROOT)
        failed = [
            f"{cat}.{name}"
            for cat, checks in results.items()
            for name, ok in checks.items()
            if not ok
        ]
        self.assertEqual(failed, [], f"Live workspace audit had failing checks: {failed}")
        self.assertTrue(results["manifests"]["tv_predictive_back"])
        self.assertTrue(results["material3_and_insets"]["nav_bar_contrast_disabled"])


if __name__ == "__main__":
    unittest.main()

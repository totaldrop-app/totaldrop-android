// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:totaldrop/ui/core/theme.dart';

void main() {
  group('Material 3 Expressive & Aurora Palette Integrity', () {
    test('Brand Aurora tokens match design specification exactly', () {
      expect(Brand.paper, const Color(0xFFF4F2FB));
      expect(Brand.ink, const Color(0xFF22184F));
      expect(Brand.accent, const Color(0xFF6D4AE0));
      expect(Brand.night, const Color(0xFF140E33));
      expect(Brand.glow, const Color(0xFFA68BFF));
      expect(Brand.mist, const Color(0xFFE2DCF6));
      expect(Brand.muted, const Color(0xFF463D72));
      expect(Brand.night2, const Color(0xFF1E1648));
      expect(Brand.glowMuted, const Color(0xFFB9B1E0));
      expect(Brand.ruleDark, const Color(0xFF2E2566));
    });

    test('fallbackScheme maps light and dark palettes to Rams elevation 0', () {
      final light = fallbackScheme(Brightness.light);
      expect(light.brightness, Brightness.light);
      expect(light.primary, Brand.accent);
      expect(light.surface, Brand.paper);
      expect(light.onSurface, Brand.ink);

      final dark = fallbackScheme(Brightness.dark);
      expect(dark.brightness, Brightness.dark);
      expect(dark.primary, Brand.glow);
      expect(dark.surface, Brand.night);
      expect(dark.onSurface, Brand.paper);
    });

    test('systemOverlayStyleFor disables status and navigation bar contrast', () {
      final lightOverlay = systemOverlayStyleFor(Brightness.light);
      expect(lightOverlay.statusBarColor, Colors.transparent);
      expect(lightOverlay.statusBarIconBrightness, Brightness.dark);
      expect(lightOverlay.statusBarBrightness, Brightness.light);
      expect(lightOverlay.systemStatusBarContrastEnforced, isFalse);
      expect(lightOverlay.systemNavigationBarColor, Colors.transparent);
      expect(lightOverlay.systemNavigationBarDividerColor, Colors.transparent);
      expect(lightOverlay.systemNavigationBarIconBrightness, Brightness.dark);
      expect(lightOverlay.systemNavigationBarContrastEnforced, isFalse);

      final darkOverlay = systemOverlayStyleFor(Brightness.dark);
      expect(darkOverlay.statusBarColor, Colors.transparent);
      expect(darkOverlay.statusBarIconBrightness, Brightness.light);
      expect(darkOverlay.statusBarBrightness, Brightness.dark);
      expect(darkOverlay.systemStatusBarContrastEnforced, isFalse);
      expect(darkOverlay.systemNavigationBarColor, Colors.transparent);
      expect(darkOverlay.systemNavigationBarDividerColor, Colors.transparent);
      expect(darkOverlay.systemNavigationBarIconBrightness, Brightness.light);
      expect(darkOverlay.systemNavigationBarContrastEnforced, isFalse);
    });

    test(
      'buildTheme configures Material 3 Expressive, predictive back, and flat surfaces',
      () {
        final theme = buildTheme(fallbackScheme(Brightness.dark));
        expect(theme.useMaterial3, isTrue);
        expect(theme.scaffoldBackgroundColor, Brand.night);
        expect(theme.appBarTheme.elevation, 0);
        expect(
          theme.appBarTheme.systemOverlayStyle,
          systemOverlayStyleFor(Brightness.dark),
        );
        expect(theme.cardTheme.elevation, 0);
        expect(
          theme.iconButtonTheme.variant,
          StyleVariant.material3Expressive,
        );
        expect(
          theme.pageTransitionsTheme.builders[TargetPlatform.android],
          isA<PredictiveBackPageTransitionsBuilder>(),
        );
        expect(
          theme.segmentedButtonTheme.style?.elevation?.resolve(
            const <WidgetState>{},
          ),
          0,
        );
        expect(
          theme.segmentedButtonTheme.style?.surfaceTintColor?.resolve(
            const <WidgetState>{},
          ),
          Colors.transparent,
        );
      },
    );

    testWidgets(
      'SystemMotion wraps its child in AnnotatedRegion<SystemUiOverlayStyle>',
      (tester) async {
        for (final brightness in Brightness.values) {
          await tester.pumpWidget(
            MaterialApp(
              key: ValueKey(brightness),
              theme: buildTheme(fallbackScheme(brightness)),
              builder: (context, child) => SystemMotion(child: child!),
              home: const SizedBox.shrink(),
            ),
          );
          await tester.pumpAndSettle();

          final regionFinder = find.descendant(
            of: find.byType(SystemMotion),
            matching: find.byType(AnnotatedRegion<SystemUiOverlayStyle>),
          );
          expect(regionFinder, findsOneWidget);
          final region = tester.widget<AnnotatedRegion<SystemUiOverlayStyle>>(
            regionFinder,
          );
          expect(region.value, systemOverlayStyleFor(brightness));
        }
      },
    );
  });

  group('Manifest and Gradle Modernization Declarations', () {
    test(
      'AndroidManifest specifies predictive back, RTL and verified App Links',
      () {
        final manifestFile = File('android/app/src/main/AndroidManifest.xml');
        expect(manifestFile.existsSync(), isTrue);
        final text = manifestFile.readAsStringSync();

        expect(
          text.contains('android:enableOnBackInvokedCallback="true"'),
          isTrue,
          reason: 'Must opt into predictive back navigation for API 33-35',
        );
        expect(
          text.contains('android:supportsRtl="true"'),
          isTrue,
          reason: 'Must support right-to-left layout mirroring',
        );
        expect(
          text.contains('android:autoVerify="true"'),
          isTrue,
          reason: 'Must verify App Links on Android',
        );
        expect(
          text.contains('android.permission.CAMERA'),
          isFalse,
          reason: 'totaldrop-android strictly prohibits camera permissions',
        );
        expect(
          text.contains('android.permission.RECORD_AUDIO'),
          isFalse,
          reason: 'totaldrop-android strictly prohibits audio permissions',
        );
        expect(
          text.contains('com.google.android.gms.permission.AD_ID'),
          isFalse,
          reason:
              'totaldrop-android strictly prohibits advertising ID permissions',
        );
      },
    );

    test(
      'build.gradle.kts pins targetSdk 37 and 16 KB uncompressed packaging',
      () {
        final gradleFile = File('android/app/build.gradle.kts');
        expect(gradleFile.existsSync(), isTrue);
        final text = gradleFile.readAsStringSync();

        expect(text.contains('targetSdk = 37'), isTrue);
        expect(text.contains('compileSdk = 37'), isTrue);
        expect(text.contains('minSdk = 35'), isTrue);
        expect(text.contains('useLegacyPackaging = false'), isTrue);
      },
    );
  });
}

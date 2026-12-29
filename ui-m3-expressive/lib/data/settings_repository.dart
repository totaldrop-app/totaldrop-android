// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../src/rust/api/transfer.dart' as bridge;

/// The few settings the app keeps on the device. Nothing here leaves it.
class SettingsRepository extends ChangeNotifier {
  SettingsRepository._(this._prefs);

  static const _serverKey = 'rendezvous_server';
  static const _privacyKey = 'privacy_mode';
  static const _setupSeenKey = 'background_setup_seen';
  static const _remindedKey = 'background_reminded';
  static const _skippedKey = 'background_skipped';

  final SharedPreferencesWithCache _prefs;

  static Future<SettingsRepository> load() async {
    final prefs = await SharedPreferencesWithCache.create(
      cacheOptions: const SharedPreferencesWithCacheOptions(
        allowList: {
          _serverKey,
          _privacyKey,
          _setupSeenKey,
          _remindedKey,
          _skippedKey,
        },
      ),
    );
    return SettingsRepository._(prefs);
  }

  String get defaultServer => bridge.defaultServer();

  String get server {
    final stored = _prefs.getString(_serverKey);
    if (stored != null && isValidServer(stored)) {
      return stored.trim();
    }
    return defaultServer;
  }

  bool get usesDefaultServer => server == defaultServer;

  static final RegExp _asciiDigits = RegExp(r'^[0-9]+$');
  static final RegExp _validHostChar = RegExp(
    r"^[A-Za-z0-9._~!\$&'()*+,;=-]+$",
  );
  static final RegExp _validUriAscii = RegExp(
    r"^[A-Za-z0-9._~!\$&'()*+,;=:@/%?\[\]-]+$",
  );
  static final RegExp _rawControlChar = RegExp(r'[\x00-\x1f\x7f-\x9f]');
  static final RegExp _badPercent = RegExp(r'%(?![0-9A-Fa-f]{2})');

  static bool _hasValidHost(String host) {
    if (host.isEmpty || !_validHostChar.hasMatch(host)) {
      return false;
    }
    final trimmed = host.endsWith('.')
        ? host.substring(0, host.length - 1)
        : host;
    return trimmed.isNotEmpty &&
        trimmed.split('.').every((label) => label.isNotEmpty);
  }

  static bool _hasValidAuthority(String authority) {
    if (authority.isEmpty || authority.contains('@')) {
      return false;
    }
    String portPart;
    if (authority.startsWith('[')) {
      final close = authority.indexOf(']');
      if (close == -1) {
        return false;
      }
      final ipv6 = authority.substring(1, close);
      if (ipv6.contains('%')) {
        return false;
      }
      try {
        Uri.parseIPv6Address(ipv6);
      } on FormatException {
        return false;
      }
      final after = authority.substring(close + 1);
      if (after.isEmpty) {
        return true;
      }
      if (!after.startsWith(':')) {
        return false;
      }
      portPart = after.substring(1);
    } else {
      final colon = authority.indexOf(':');
      if (colon == -1) {
        return _hasValidHost(authority);
      }
      final host = authority.substring(0, colon);
      portPart = authority.substring(colon + 1);
      if (!_hasValidHost(host) || portPart.contains(':')) {
        return false;
      }
    }
    if (portPart.isEmpty ||
        portPart.startsWith('0') ||
        !_asciiDigits.hasMatch(portPart)) {
      return false;
    }
    final port = int.tryParse(portPart);
    return port != null && port >= 1 && port <= 65535;
  }

  /// Only lowercase `wss://` servers matching
  /// `totaldrop_core::rendezvous::check_url` authority, host, port, and ASCII
  /// URI rules are accepted from the app.
  static bool isValidServer(String url) {
    if (_rawControlChar.hasMatch(url)) {
      return false;
    }
    final v = url.trim();
    if (v.isEmpty || v.contains('#') || !v.startsWith('wss://')) {
      return false;
    }
    final afterScheme = v.substring(6);
    var authEnd = afterScheme.length;
    final slash = afterScheme.indexOf('/');
    final query = afterScheme.indexOf('?');
    if (slash != -1 && slash < authEnd) {
      authEnd = slash;
    }
    if (query != -1 && query < authEnd) {
      authEnd = query;
    }
    final authority = afterScheme.substring(0, authEnd);
    final tail = afterScheme.substring(authEnd);
    if (!_hasValidAuthority(authority)) {
      return false;
    }
    if (tail.isNotEmpty &&
        (!_validUriAscii.hasMatch(tail) || _badPercent.hasMatch(tail))) {
      return false;
    }
    final uri = Uri.tryParse(v);
    return uri != null &&
        uri.scheme == 'wss' &&
        uri.hasAuthority &&
        uri.host.isNotEmpty &&
        uri.userInfo.isEmpty;
  }

  Future<void> setServer(String url) async {
    if (!isValidServer(url)) {
      throw ArgumentError.value(url, 'url', 'Invalid wss:// server URL');
    }
    final v = url.trim();
    if (v == defaultServer) {
      await _prefs.remove(_serverKey);
    } else {
      await _prefs.setString(_serverKey, v);
    }
    notifyListeners();
  }

  /// Privacy mode: every transfer goes through the relay only, so the
  /// other device never learns this device's IP address. Off by default.
  bool get privacyMode => _prefs.getBool(_privacyKey) ?? false;

  Future<void> setPrivacyMode(bool on) async {
    if (on) {
      await _prefs.setBool(_privacyKey, true);
    } else {
      await _prefs.remove(_privacyKey);
    }
    notifyListeners();
  }

  /// The first-run page about background transfers was shown (#338),
  /// whatever the person chose on it.
  bool get backgroundSetupSeen => _prefs.getBool(_setupSeenKey) ?? false;

  /// [skipped]: the person chose "Not now" rather than "Done".
  Future<void> setBackgroundSetupSeen({required bool skipped}) async {
    await _prefs.setBool(_setupSeenKey, true);
    if (skipped) {
      await _prefs.setBool(_skippedKey, true);
    } else {
      await _prefs.remove(_skippedKey);
    }
  }

  bool get backgroundSkipped => _prefs.getBool(_skippedKey) ?? false;

  /// The one reminder, after a transfer first left the screen while the
  /// restrictions were still on, was shown.
  bool get backgroundReminded => _prefs.getBool(_remindedKey) ?? false;

  Future<void> setBackgroundReminded() => _prefs.setBool(_remindedKey, true);

  Future<void> resetServer() async {
    await _prefs.remove(_serverKey);
    notifyListeners();
  }
}

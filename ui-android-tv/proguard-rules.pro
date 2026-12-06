# SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# R8 / ProGuard keep rules for TotalDrop Android TV (libtotaldrop_app_rust.so JNI boundary).

# Preserve native JNI method names called by app.totaldrop.tv.NativeTotalDropRustBridge.
-keepclassmembers class app.totaldrop.tv.NativeTotalDropRustBridge {
    native <methods>;
}
-keepclassmembers class app.totaldrop.tv.NativeTotalDropRustBridge$Companion {
    native <methods>;
}

# Preserve the JNI callback interface invoked from Rust (JniEventSink::emit -> onEventJson).
-keep class app.totaldrop.tv.TvNativeEventSink {
    public void onEventJson(java.lang.String);
}
-keep class * implements app.totaldrop.tv.TvNativeEventSink {
    public void onEventJson(java.lang.String);
}

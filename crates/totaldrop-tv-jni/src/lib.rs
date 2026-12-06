// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

//! Audited Rust JNI boundary for **TotalDrop on Android TV / Google TV**.
//!
//! All cryptography (`totaldrop-crypto`), wire protocol parsing (`totaldrop-proto`),
//! transfer orchestration (`totaldrop-core`), and 35-language localization
//! (`totaldrop-l10n`) remain in safe crates with `unsafe_code = "forbid"`.
//!
//! Inside this crate:
//! - [`bridge`] is 100% safe Rust (`#![forbid(unsafe_code)]`) and owns the
//!   opaque monotonic `u64` handle table, Tokio runtime, DTO serialization, and
//!   locale negotiation logic.
//! - `jni_exports` is the minimal `extern "system"` entry layer, wrapping every
//!   export in `std::panic::catch_unwind`, popping JNI local frames per callback,
//!   clearing JVM exceptions on failure, and enforcing strict UTF-8 / length caps.

pub mod bridge;
mod jni_exports;

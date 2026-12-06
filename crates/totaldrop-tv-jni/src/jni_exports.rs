// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

//! Minimal audited JNI export boundary for `app.totaldrop.tv.NativeTotalDropRustBridge`.
//!
//! Every exported function:
//! - Wraps execution in [`std::panic::catch_unwind`] so a Rust panic can never
//!   unwind across the C/JNI ABI.
//! - Uses safe `JObject<'local>` arguments, pops a JNI local frame per callback,
//!   and clears pending JVM exceptions on error paths.
//! - Rejects strings exceeding [`bridge::MAX_JNI_TEXT_BYTES`] before entering
//!   the core.
//! - Transfers structured values as JSON envelopes (`BridgeResult<T>`) and
//!   opaque monotonic `u64` handle IDs rather than raw pointers.

use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::Arc;

use jni::JNIEnv;
use jni::JavaVM;
use jni::objects::{GlobalRef, JClass, JObject, JString, JValue};
use jni::sys::{jboolean, jlong, jstring};

use crate::bridge::{
    self, BridgeResult, MAX_JNI_LINK_BYTES, MAX_JNI_TEXT_BYTES, TvTransferError, TvTransferEventDto,
};

fn clear_pending_exception(env: &mut JNIEnv<'_>) {
    if env.exception_check().unwrap_or(false) {
        let _ = env.exception_clear();
    }
}

fn read_jstring(
    env: &mut JNIEnv<'_>,
    input: &JString<'_>,
    max_bytes: usize,
) -> Result<String, TvTransferError> {
    if input.is_null() {
        return Err(TvTransferError::other("null JNI string argument"));
    }
    let java_str = match env.get_string(input) {
        Ok(s) => s,
        Err(e) => {
            clear_pending_exception(env);
            return Err(TvTransferError::other(format!(
                "JNI string read failed: {e}"
            )));
        }
    };
    let rust_str: String = java_str.into();
    if rust_str.len() > max_bytes {
        return Err(TvTransferError::other(
            "JNI string exceeds maximum allowed byte size",
        ));
    }
    Ok(rust_str)
}

fn read_optional_jstring(
    env: &mut JNIEnv<'_>,
    input: &JString<'_>,
    max_bytes: usize,
) -> Option<String> {
    if input.is_null() {
        return None;
    }
    read_jstring(env, input, max_bytes).ok()
}

fn to_jstring(env: &mut JNIEnv<'_>, value: &str) -> jstring {
    match env.new_string(value) {
        Ok(s) => s.into_raw(),
        Err(_) => {
            clear_pending_exception(env);
            std::ptr::null_mut()
        }
    }
}

fn handle_from_jlong(raw: jlong) -> u64 {
    u64::try_from(raw).unwrap_or(0)
}

fn jlong_from_handle(handle: u64) -> jlong {
    i64::try_from(handle).unwrap_or(0)
}

#[derive(Clone)]
struct JniEventSink {
    vm: Arc<JavaVM>,
    global_sink: Arc<GlobalRef>,
}

impl JniEventSink {
    fn new(env: &mut JNIEnv<'_>, sink: &JObject<'_>) -> Option<Self> {
        if sink.is_null() {
            return None;
        }
        let vm = match env.get_java_vm() {
            Ok(vm) => Arc::new(vm),
            Err(_) => {
                clear_pending_exception(env);
                return None;
            }
        };
        let global_sink = match env.new_global_ref(sink) {
            Ok(g) => Arc::new(g),
            Err(_) => {
                clear_pending_exception(env);
                return None;
            }
        };
        Some(Self { vm, global_sink })
    }

    fn emit(&self, event: TvTransferEventDto) {
        let Ok(json) = serde_json::to_string(&event) else {
            return;
        };
        let Ok(mut thread_env) = self.vm.attach_current_thread() else {
            return;
        };
        let _ = thread_env.with_local_frame(16, |frame_env| -> jni::errors::Result<()> {
            match frame_env.new_string(&json) {
                Ok(jjson) => {
                    let arg = JValue::Object(&jjson);
                    let _ = frame_env.call_method(
                        self.global_sink.as_obj(),
                        "onEventJson",
                        "(Ljava/lang/String;)V",
                        &[arg],
                    );
                    clear_pending_exception(frame_env);
                }
                Err(_) => {
                    clear_pending_exception(frame_env);
                }
            }
            Ok(())
        });
    }
}

/// Returns the default rendezvous server URL (`wss://rendezvous.totaldrop.app`).
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeDefaultServer<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        to_jstring(&mut env, bridge::default_server())
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Returns the maximum allowed UTF-8 text transfer byte length.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeMaxTextBytes<
    'local,
>(
    _env: JNIEnv<'local>,
    _class: JClass<'local>,
) -> jlong {
    catch_unwind(AssertUnwindSafe(bridge::max_text_bytes)).unwrap_or(0)
}

/// Normalizes a typed or pasted transfer code; returns `null` if invalid.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeNormalizeCode<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    input: JString<'local>,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        let Some(raw) = read_optional_jstring(&mut env, &input, MAX_JNI_LINK_BYTES) else {
            return std::ptr::null_mut();
        };
        match bridge::normalize_code(&raw) {
            Some(code) => to_jstring(&mut env, &code),
            None => std::ptr::null_mut(),
        }
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Strictly parses a verified TotalDrop receive link (`T19`); returns `null` if invalid.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeCodeFromLink<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    link: JString<'local>,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        let Some(raw) = read_optional_jstring(&mut env, &link, MAX_JNI_LINK_BYTES) else {
            return std::ptr::null_mut();
        };
        match bridge::code_from_link(&raw) {
            Some(code) => to_jstring(&mut env, &code),
            None => std::ptr::null_mut(),
        }
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Unveils hidden BiDi/control characters in an untrusted filename or label.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeRevealControls<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    name: JString<'local>,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        let raw = read_optional_jstring(&mut env, &name, MAX_JNI_TEXT_BYTES).unwrap_or_default();
        let safe = bridge::reveal_controls(&raw);
        to_jstring(&mut env, &safe)
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Returns a JSON-encoded `TvShownTextDto` unveiling hidden characters and bounding display length.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeShownTextJson<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    text: JString<'local>,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        let raw = read_optional_jstring(&mut env, &text, MAX_JNI_TEXT_BYTES).unwrap_or_default();
        let dto = bridge::shown_text(&raw);
        let json = serde_json::to_string(&dto).unwrap_or_default();
        to_jstring(&mut env, &json)
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Negotiates the best locale from JSON string arrays `preferences_json` and `available_json`.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeNegotiateLocaleJson<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    preferences_json: JString<'local>,
    available_json: JString<'local>,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        let Some(prefs_raw) =
            read_optional_jstring(&mut env, &preferences_json, MAX_JNI_LINK_BYTES)
        else {
            return std::ptr::null_mut();
        };
        let Some(avail_raw) = read_optional_jstring(&mut env, &available_json, MAX_JNI_LINK_BYTES)
        else {
            return std::ptr::null_mut();
        };
        let Ok(prefs): Result<Vec<String>, _> = serde_json::from_str(&prefs_raw) else {
            return std::ptr::null_mut();
        };
        let Ok(avail): Result<Vec<String>, _> = serde_json::from_str(&avail_raw) else {
            return std::ptr::null_mut();
        };
        match bridge::negotiate_locale(&prefs, &avail) {
            Some(tag) => to_jstring(&mut env, &tag),
            None => std::ptr::null_mut(),
        }
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Allocates a new opaque `Stop` handle ID.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeNewStopper<'local>(
    _env: JNIEnv<'local>,
    _class: JClass<'local>,
) -> jlong {
    catch_unwind(AssertUnwindSafe(
        || jlong_from_handle(bridge::new_stopper()),
    ))
    .unwrap_or(0)
}

/// Triggers cooperative cancellation on `stopper_id`.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeStopTransfer<
    'local,
>(
    _env: JNIEnv<'local>,
    _class: JClass<'local>,
    stopper_id: jlong,
) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        bridge::stop_transfer(handle_from_jlong(stopper_id));
    }));
}

/// Releases `stopper_id` from the Rust handle registry.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeDisposeStopper<
    'local,
>(
    _env: JNIEnv<'local>,
    _class: JClass<'local>,
    stopper_id: jlong,
) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        bridge::dispose_stopper(handle_from_jlong(stopper_id));
    }));
}

/// Releases an unused send session handle from the Rust registry.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeDisposeSendSession<
    'local,
>(
    _env: JNIEnv<'local>,
    _class: JClass<'local>,
    session_id: jlong,
) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        bridge::dispose_send_session(handle_from_jlong(session_id));
    }));
}

/// Releases an unanswered incoming offer handle from the Rust registry.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeDisposeOffer<
    'local,
>(
    _env: JNIEnv<'local>,
    _class: JClass<'local>,
    offer_id: jlong,
) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        bridge::dispose_offer(handle_from_jlong(offer_id));
    }));
}

/// Prepares a file send session and returns a `BridgeResult<TvSendSessionDto>` JSON string.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativePrepareSendJson<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    server: JString<'local>,
    paths_json: JString<'local>,
    strong: jboolean,
    privacy: jboolean,
    stopper_id: jlong,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        let res = (|| {
            let server_str = read_jstring(&mut env, &server, MAX_JNI_LINK_BYTES)?;
            let paths_raw = read_jstring(&mut env, &paths_json, MAX_JNI_TEXT_BYTES)?;
            let paths: Vec<String> = serde_json::from_str(&paths_raw)
                .map_err(|e| TvTransferError::other(format!("invalid paths JSON: {e}")))?;
            bridge::prepare_send(
                server_str,
                paths,
                strong != 0,
                privacy != 0,
                handle_from_jlong(stopper_id),
            )
        })();
        let json = BridgeResult::to_json(res);
        to_jstring(&mut env, &json)
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Prepares an in-memory UTF-8 text send session and returns a `BridgeResult<TvSendSessionDto>` JSON string.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativePrepareSendTextJson<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    server: JString<'local>,
    text: JString<'local>,
    strong: jboolean,
    privacy: jboolean,
    stopper_id: jlong,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        let res = (|| {
            let server_str = read_jstring(&mut env, &server, MAX_JNI_LINK_BYTES)?;
            let text_str = read_jstring(&mut env, &text, MAX_JNI_TEXT_BYTES)?;
            bridge::prepare_send_text(
                server_str,
                text_str,
                strong != 0,
                privacy != 0,
                handle_from_jlong(stopper_id),
            )
        })();
        let json = BridgeResult::to_json(res);
        to_jstring(&mut env, &json)
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Runs a prepared send session, streaming JSON events to `sink.onEventJson(String)`.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeRunSend<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    session_id: jlong,
    stopper_id: jlong,
    sink: JObject<'local>,
) {
    let session_handle = handle_from_jlong(session_id);
    let stopper_handle = handle_from_jlong(stopper_id);
    let event_sink = match catch_unwind(AssertUnwindSafe(|| JniEventSink::new(&mut env, &sink))) {
        Ok(Some(s)) => s,
        _ => {
            bridge::dispose_send_session(session_handle);
            return;
        }
    };
    let fallback_sink = event_sink.clone();
    let run_result = catch_unwind(AssertUnwindSafe(move || {
        bridge::run_send(session_handle, stopper_handle, move |ev| {
            event_sink.emit(ev)
        });
    }));
    if run_result.is_err() {
        bridge::dispose_send_session(session_handle);
        let _ = catch_unwind(AssertUnwindSafe(|| {
            fallback_sink.emit(TvTransferEventDto::failed(TvTransferError::other(
                "native send bridge panicked",
            )));
        }));
    }
}

/// Connects to a sender using `code` and returns a `BridgeResult<TvIncomingOfferDto>` JSON string.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeConnectReceiveJson<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    server: JString<'local>,
    code: JString<'local>,
    privacy: jboolean,
    stopper_id: jlong,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        let res = (|| {
            let server_str = read_jstring(&mut env, &server, MAX_JNI_LINK_BYTES)?;
            let code_str = read_jstring(&mut env, &code, MAX_JNI_LINK_BYTES)?;
            bridge::connect_receive(
                server_str,
                code_str,
                privacy != 0,
                handle_from_jlong(stopper_id),
            )
        })();
        let json = BridgeResult::to_json(res);
        to_jstring(&mut env, &json)
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Accepts an incoming file offer, streaming JSON events to `sink.onEventJson(String)`.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeAcceptOffer<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    offer_id: jlong,
    destination: JString<'local>,
    stopper_id: jlong,
    sink: JObject<'local>,
) {
    let offer_handle = handle_from_jlong(offer_id);
    let stopper_handle = handle_from_jlong(stopper_id);
    let event_sink = match catch_unwind(AssertUnwindSafe(|| JniEventSink::new(&mut env, &sink))) {
        Ok(Some(s)) => s,
        _ => {
            bridge::dispose_offer(offer_handle);
            return;
        }
    };
    let dest = match catch_unwind(AssertUnwindSafe(|| {
        read_jstring(&mut env, &destination, MAX_JNI_LINK_BYTES)
    })) {
        Ok(Ok(dest)) => dest,
        Ok(Err(err)) => {
            bridge::dispose_offer(offer_handle);
            let _ = catch_unwind(AssertUnwindSafe(|| {
                event_sink.emit(TvTransferEventDto::failed(err));
            }));
            return;
        }
        Err(_) => {
            bridge::dispose_offer(offer_handle);
            let _ = catch_unwind(AssertUnwindSafe(|| {
                event_sink.emit(TvTransferEventDto::failed(TvTransferError::other(
                    "native accept destination read panicked",
                )));
            }));
            return;
        }
    };
    let fallback_sink = event_sink.clone();
    let run_result = catch_unwind(AssertUnwindSafe(move || {
        bridge::accept_offer(offer_handle, dest, stopper_handle, move |ev| {
            event_sink.emit(ev)
        });
    }));
    if run_result.is_err() {
        bridge::dispose_offer(offer_handle);
        let _ = catch_unwind(AssertUnwindSafe(|| {
            fallback_sink.emit(TvTransferEventDto::failed(TvTransferError::other(
                "native accept bridge panicked",
            )));
        }));
    }
}

/// Accepts an incoming text note offer in memory, streaming JSON events to `sink.onEventJson(String)`.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeAcceptText<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    offer_id: jlong,
    stopper_id: jlong,
    sink: JObject<'local>,
) {
    let offer_handle = handle_from_jlong(offer_id);
    let stopper_handle = handle_from_jlong(stopper_id);
    let event_sink = match catch_unwind(AssertUnwindSafe(|| JniEventSink::new(&mut env, &sink))) {
        Ok(Some(s)) => s,
        _ => {
            bridge::dispose_offer(offer_handle);
            return;
        }
    };
    let fallback_sink = event_sink.clone();
    let run_result = catch_unwind(AssertUnwindSafe(move || {
        bridge::accept_text(offer_handle, stopper_handle, move |ev| event_sink.emit(ev));
    }));
    if run_result.is_err() {
        bridge::dispose_offer(offer_handle);
        let _ = catch_unwind(AssertUnwindSafe(|| {
            fallback_sink.emit(TvTransferEventDto::failed(TvTransferError::other(
                "native accept text bridge panicked",
            )));
        }));
    }
}

/// Declines an incoming offer and returns a `BridgeResult<bool>` JSON string.
#[unsafe(no_mangle)]
pub extern "system" fn Java_app_totaldrop_tv_NativeTotalDropRustBridge_nativeDeclineOfferJson<
    'local,
>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    offer_id: jlong,
) -> jstring {
    catch_unwind(AssertUnwindSafe(|| {
        let res = bridge::decline_offer(handle_from_jlong(offer_id)).map(|()| true);
        let json = BridgeResult::to_json(res);
        to_jstring(&mut env, &json)
    }))
    .unwrap_or(std::ptr::null_mut())
}

// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

//! Safe Rust bridge core for TotalDrop on Android TV (`#![forbid(unsafe_code)]`).
//!
//! All native handles exposed to Kotlin are opaque monotonic `u64` identifiers
//! stored in [`HandleRegistry`] rather than raw heap pointers, eliminating
//! use-after-free, double-free, and pointer-forgery hazards across JNI.

#![forbid(unsafe_code)]

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, LazyLock, Mutex};

use serde::{Deserialize, Serialize};
use totaldrop_core::{
    Event, IncomingOffer, PathOptions, PreparedSend, ReceiveOptions, SendOptions, Stop,
};

/// Maximum characters shown in the TV text viewer before truncation.
pub const SHOWN_CHARS: usize = 16 * 1024;

/// Maximum UTF-8 bytes accepted for a single string crossing the JNI boundary.
pub const MAX_JNI_TEXT_BYTES: usize = 2 * 1024 * 1024;

/// Maximum UTF-8 bytes accepted for an incoming link, code, or destination path.
pub const MAX_JNI_LINK_BYTES: usize = 4096;

/// Maximum number of locale tags accepted in a single negotiation call.
pub const MAX_LOCALE_TAGS: usize = 64;

static RUNTIME: LazyLock<tokio::runtime::Runtime> = LazyLock::new(|| {
    tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .enable_all()
        .thread_name("totaldrop-tv")
        .build()
        .unwrap_or_else(|_| std::process::abort())
});

#[derive(Default)]
struct HandleStore {
    stoppers: HashMap<u64, Stop>,
    sends: HashMap<u64, PreparedSend>,
    offers: HashMap<u64, IncomingOffer>,
}

/// Safe opaque handle table keyed by non-zero monotonic `u64` identifiers.
struct HandleRegistry {
    next_id: AtomicU64,
    store: Mutex<HandleStore>,
}

impl HandleRegistry {
    fn new() -> Self {
        Self {
            next_id: AtomicU64::new(1),
            store: Mutex::new(HandleStore::default()),
        }
    }

    fn alloc_id(&self) -> u64 {
        loop {
            let id = self.next_id.fetch_add(1, Ordering::Relaxed);
            if id != 0 {
                return id;
            }
        }
    }

    fn insert_stopper(&self, stop: Stop) -> u64 {
        let id = self.alloc_id();
        if let Ok(mut guard) = self.store.lock() {
            guard.stoppers.insert(id, stop);
        }
        id
    }

    fn get_stopper(&self, id: u64) -> Option<Stop> {
        if id == 0 {
            return None;
        }
        self.store
            .lock()
            .ok()
            .and_then(|g| g.stoppers.get(&id).cloned())
    }

    fn remove_stopper(&self, id: u64) -> Option<Stop> {
        if id == 0 {
            return None;
        }
        self.store
            .lock()
            .ok()
            .and_then(|mut g| g.stoppers.remove(&id))
    }

    fn insert_send(&self, send: PreparedSend) -> u64 {
        let id = self.alloc_id();
        if let Ok(mut guard) = self.store.lock() {
            guard.sends.insert(id, send);
        }
        id
    }

    fn take_send(&self, id: u64) -> Option<PreparedSend> {
        if id == 0 {
            return None;
        }
        self.store.lock().ok().and_then(|mut g| g.sends.remove(&id))
    }

    fn insert_offer(&self, offer: IncomingOffer) -> u64 {
        let id = self.alloc_id();
        if let Ok(mut guard) = self.store.lock() {
            guard.offers.insert(id, offer);
        }
        id
    }

    fn take_offer(&self, id: u64) -> Option<IncomingOffer> {
        if id == 0 {
            return None;
        }
        self.store
            .lock()
            .ok()
            .and_then(|mut g| g.offers.remove(&id))
    }
}

static REGISTRY: LazyLock<HandleRegistry> = LazyLock::new(HandleRegistry::new);

fn clamp_usize(v: usize) -> i64 {
    i64::try_from(v).unwrap_or(i64::MAX)
}

fn clamp_u64(v: u64) -> i64 {
    i64::try_from(v).unwrap_or(i64::MAX)
}

fn route(privacy: bool) -> PathOptions {
    PathOptions {
        relay_only: privacy,
        ..PathOptions::default()
    }
}

/// Categorized transfer error variants mapped from `totaldrop_core::Error`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum TvErrorKind {
    /// Transfer code did not match (mistyped or MITM attempt).
    WrongCode,
    /// Remote peer disconnected before completion.
    PeerLeft,
    /// Receiver explicitly declined the incoming offer.
    Declined,
    /// Remote peer cancelled the transfer.
    Cancelled,
    /// Transfer was stopped locally on the TV.
    Stopped,
    /// Transfer code failed syntax or wordlist validation.
    InvalidCode,
    /// Rendezvous server reports no active sender for this code.
    CodeNotInUse,
    /// Sender code expired before any receiver connected.
    CodeExpired,
    /// Rendezvous server URL is invalid (must start with `wss://`).
    BadServer,
    /// Rendezvous server could not be reached or refused the request.
    Server,
    /// Neither direct QUIC nor encrypted relay connected.
    Connect,
    /// Incoming offer violated a protocol or safety invariant.
    InvalidOffer,
    /// Local storage read/write failure or insufficient storage.
    Storage,
    /// Received text payload failed authentication or UTF-8 validation.
    TextDamaged,
    /// Unexpected internal or bridge error.
    Other,
}

/// Serializable error payload returned across the JNI boundary.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TvTransferError {
    /// Error category used by Kotlin to pick the error label.
    pub kind: TvErrorKind,
    /// Technical diagnostic message in English.
    pub detail: String,
    /// Optional structured cause key (`TimedOut`, `DiskFull`, etc.).
    pub cause: String,
}

impl TvTransferError {
    /// Builds an `Other` error with no structured cause.
    #[must_use]
    pub fn other(detail: impl Into<String>) -> Self {
        Self {
            kind: TvErrorKind::Other,
            detail: detail.into(),
            cause: String::new(),
        }
    }

    fn stopped() -> Self {
        Self::from(totaldrop_core::Error::Stopped)
    }

    fn on_connect(err: totaldrop_core::Error) -> Self {
        if err.is_code_not_in_use() {
            Self {
                kind: TvErrorKind::CodeNotInUse,
                ..err.into()
            }
        } else {
            err.into()
        }
    }

    fn on_send(err: totaldrop_core::Error) -> Self {
        if err.is_code_not_in_use() {
            Self {
                kind: TvErrorKind::CodeExpired,
                ..err.into()
            }
        } else {
            err.into()
        }
    }
}

impl From<totaldrop_core::Error> for TvTransferError {
    fn from(err: totaldrop_core::Error) -> Self {
        use totaldrop_core::Error as E;
        let detail = err.to_string();
        let cause = err.cause().as_str().to_owned();
        let kind = match err {
            E::WrongCode => TvErrorKind::WrongCode,
            E::PeerLeft => TvErrorKind::PeerLeft,
            E::Rejected(_) => TvErrorKind::Declined,
            E::Cancelled(_) => TvErrorKind::Cancelled,
            E::Stopped => TvErrorKind::Stopped,
            E::Code(_) => TvErrorKind::InvalidCode,
            E::Rendezvous(_) if err.is_bad_server_address() => TvErrorKind::BadServer,
            E::Rendezvous(_) => TvErrorKind::Server,
            E::Connect(_) => TvErrorKind::Connect,
            E::InvalidOffer(_) => TvErrorKind::InvalidOffer,
            E::Io(_) => TvErrorKind::Storage,
            _ => TvErrorKind::Other,
        };
        Self {
            kind,
            detail,
            cause,
        }
    }
}

/// Envelope returned from fallible JSON-over-JNI calls.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BridgeResult<T> {
    /// Present when the operation succeeded.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ok: Option<T>,
    /// Present when the operation failed.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub err: Option<TvTransferError>,
}

impl<T: Serialize> BridgeResult<T> {
    /// Serializes a Rust `Result` into a JSON envelope string.
    #[must_use]
    pub fn to_json(result: Result<T, TvTransferError>) -> String {
        let envelope = match result {
            Ok(val) => Self {
                ok: Some(val),
                err: None,
            },
            Err(err) => Self {
                ok: None,
                err: Some(err),
            },
        };
        serde_json::to_string(&envelope).unwrap_or_else(|_| {
            r#"{"err":{"kind":"Other","detail":"JSON serialization failed","cause":""}}"#.to_owned()
        })
    }
}

/// Prepared send session metadata paired with its opaque `u64` handle.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TvSendSessionDto {
    /// Opaque handle stored inside [`HandleRegistry`].
    pub handle: u64,
    /// Canonical English transfer code (e.g. `7-harbor-rocket`).
    pub code: String,
    /// Number of offered items.
    pub items: i64,
    /// Total offered bytes.
    pub total_bytes: i64,
}

/// Incoming transfer offer metadata paired with its opaque `u64` handle.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TvIncomingOfferDto {
    /// Opaque handle stored inside [`HandleRegistry`].
    pub handle: u64,
    /// Number of files in the offer.
    pub files: i64,
    /// Number of directories in the offer.
    pub folders: i64,
    /// Total byte size of the offer.
    pub total_bytes: i64,
    /// Top-level offered names (sanitized before display via [`reveal_controls`]).
    pub names: Vec<String>,
    /// Four SAS verification words; sender and receiver must compare them.
    pub words: Vec<String>,
    /// `true` when the offer carries an in-memory UTF-8 text note rather than files.
    pub is_text: bool,
}

/// Completed transfer summary.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TvTransferSummaryDto {
    /// Count of verified files.
    pub files_ok: i64,
    /// Count of damaged files discarded on arrival.
    pub files_failed: i64,
    /// Total bytes transferred.
    pub bytes: i64,
    /// Saved top-level destination paths (empty for sender or text transfers).
    pub saved: Vec<String>,
    /// Verified in-memory received text payload (`accept_text`).
    pub text: Option<String>,
}

/// Streaming event discriminator.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum TvEventKind {
    /// Waiting for peer connection.
    Waiting,
    /// Hybrid CPace + Noise XXpsk3 + ML-KEM-768 handshake completed; `words` populated.
    Connected,
    /// Byte progress update (`done` / `total`).
    Progress,
    /// Transfer finished successfully; terminal event.
    Finished,
    /// Transfer failed; terminal event.
    Failed,
}

/// Streaming progress/completion event delivered to Kotlin.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TvTransferEventDto {
    /// Event kind.
    pub kind: TvEventKind,
    /// Four verification words when `kind == Connected`.
    pub words: Vec<String>,
    /// Bytes moved so far when `kind == Progress`.
    pub done: i64,
    /// Total expected bytes when `kind == Progress`.
    pub total: i64,
    /// Summary when `kind == Finished`.
    pub summary: Option<TvTransferSummaryDto>,
    /// Error payload when `kind == Failed`.
    pub error: Option<TvTransferError>,
}

impl TvTransferEventDto {
    fn of(kind: TvEventKind) -> Self {
        Self {
            kind,
            words: Vec::new(),
            done: 0,
            total: 0,
            summary: None,
            error: None,
        }
    }

    pub(crate) fn failed(error: TvTransferError) -> Self {
        Self {
            error: Some(error),
            ..Self::of(TvEventKind::Failed)
        }
    }
}

/// Sanitized, length-bounded text representation for safe UI rendering.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TvShownTextDto {
    /// Text with hidden BiDi/control characters revealed as `<U+XXXX>`, truncated to [`SHOWN_CHARS`].
    pub text: String,
    /// `true` when truncated for display performance.
    pub short: bool,
    /// `true` when hidden BiDi or control codepoints were unveiled.
    pub hidden: bool,
}

/// Returns the default TotalDrop rendezvous server URL.
#[must_use]
pub fn default_server() -> &'static str {
    totaldrop_core::rendezvous::DEFAULT_SERVER
}

/// Returns the maximum UTF-8 byte length permitted for in-memory text transfers.
#[must_use]
pub fn max_text_bytes() -> i64 {
    clamp_u64(totaldrop_core::MAX_TEXT)
}

/// Extracts and canonicalizes a transfer code from user input or clipboard text.
#[must_use]
pub fn normalize_code(input: &str) -> Option<String> {
    if input.len() > MAX_JNI_LINK_BYTES {
        return None;
    }
    totaldrop_proto::TransferCode::find(input).map(|c| c.to_string())
}

/// Strictly parses a `https://totaldrop.app/r#<code>` or `totaldrop://r/<code>` link (`T19`).
#[must_use]
pub fn code_from_link(link: &str) -> Option<String> {
    if link.len() > MAX_JNI_LINK_BYTES {
        return None;
    }
    totaldrop_proto::TransferCode::from_link(link).map(|c| c.to_string())
}

/// Reveals hidden BiDi and control characters inside an untrusted filename or label.
#[must_use]
pub fn reveal_controls(name: &str) -> String {
    totaldrop_l10n::reveal_controls(name)
}

/// Unveils hidden BiDi/control codepoints in received text and bounds display length.
#[must_use]
pub fn shown_text(text: &str) -> TvShownTextDto {
    let revealed = totaldrop_l10n::reveal_text(text);
    let hidden = revealed != text.replace("\r\n", "\n");
    match revealed.char_indices().nth(SHOWN_CHARS) {
        Some((at, _)) => TvShownTextDto {
            text: revealed.get(..at).unwrap_or(&revealed).to_owned(),
            short: true,
            hidden,
        },
        None => TvShownTextDto {
            text: revealed,
            short: false,
            hidden,
        },
    }
}

/// Negotiates the best matching locale tag using `totaldrop-l10n` (ADR 0008).
#[must_use]
pub fn negotiate_locale(preferences: &[String], available: &[String]) -> Option<String> {
    let prefs: Vec<_> = preferences
        .iter()
        .take(MAX_LOCALE_TAGS)
        .filter_map(|p| totaldrop_l10n::locale::parse(p))
        .collect();
    let avail: Vec<&str> = available
        .iter()
        .take(MAX_LOCALE_TAGS)
        .map(String::as_str)
        .collect();
    totaldrop_l10n::locale::negotiate(&prefs, &avail).map(str::to_owned)
}

/// Allocates a new opaque `Stop` handle ID.
#[must_use]
pub fn new_stopper() -> u64 {
    REGISTRY.insert_stopper(Stop::new())
}

/// Triggers cooperative cancellation on `stopper_id`. Safe to call repeatedly or with unknown IDs.
pub fn stop_transfer(stopper_id: u64) {
    if let Some(stop) = REGISTRY.get_stopper(stopper_id) {
        stop.stop();
    }
}

/// Removes `stopper_id` from [`HandleRegistry`], releasing its underlying resources.
pub fn dispose_stopper(stopper_id: u64) {
    let _ = REGISTRY.remove_stopper(stopper_id);
}

/// Removes an unused prepared send session from [`HandleRegistry`], releasing its mailbox reservation.
pub fn dispose_send_session(session_id: u64) {
    let _ = REGISTRY.take_send(session_id);
}

/// Removes an unanswered incoming offer from [`HandleRegistry`].
pub fn dispose_offer(offer_id: u64) {
    let _ = REGISTRY.take_offer(offer_id);
}

/// Prepares a file/folder send session and returns its opaque handle and transfer code.
pub fn prepare_send(
    server: String,
    paths: Vec<String>,
    strong: bool,
    privacy: bool,
    stopper_id: u64,
) -> Result<TvSendSessionDto, TvTransferError> {
    let stop = REGISTRY
        .get_stopper(stopper_id)
        .ok_or_else(|| TvTransferError::other("invalid stopper handle"))?;
    RUNTIME.block_on(async move {
        let opts = SendOptions {
            server,
            words: if strong { 3 } else { 2 },
            paths: route(privacy),
        };
        let path_bufs: Vec<PathBuf> = paths.into_iter().map(PathBuf::from).collect();
        let prepared = tokio::select! {
            biased;
            () = stop.stopped() => return Err(TvTransferError::stopped()),
            res = PreparedSend::new(&opts, path_bufs) => res?,
        };
        let (items, total_bytes) = prepared.totals();
        let code = prepared.code().to_string();
        let handle = REGISTRY.insert_send(prepared);
        Ok(TvSendSessionDto {
            handle,
            code,
            items: clamp_usize(items),
            total_bytes: clamp_u64(total_bytes),
        })
    })
}

/// Prepares an in-memory UTF-8 text note send session (`<= 1 MiB`) and returns its handle and code.
pub fn prepare_send_text(
    server: String,
    text: String,
    strong: bool,
    privacy: bool,
    stopper_id: u64,
) -> Result<TvSendSessionDto, TvTransferError> {
    let stop = REGISTRY
        .get_stopper(stopper_id)
        .ok_or_else(|| TvTransferError::other("invalid stopper handle"))?;
    RUNTIME.block_on(async move {
        let opts = SendOptions {
            server,
            words: if strong { 3 } else { 2 },
            paths: route(privacy),
        };
        let prepared = tokio::select! {
            biased;
            () = stop.stopped() => return Err(TvTransferError::stopped()),
            res = PreparedSend::text(&opts, &text, totaldrop_core::TEXT_FILE) => res?,
        };
        let (items, total_bytes) = prepared.totals();
        let code = prepared.code().to_string();
        let handle = REGISTRY.insert_send(prepared);
        Ok(TvSendSessionDto {
            handle,
            code,
            items: clamp_usize(items),
            total_bytes: clamp_u64(total_bytes),
        })
    })
}

fn core_events<F>(cb: Arc<Mutex<F>>) -> totaldrop_core::Events
where
    F: FnMut(TvTransferEventDto) + Send + 'static,
{
    Arc::new(move |event| {
        let dto = match event {
            Event::Waiting => TvTransferEventDto::of(TvEventKind::Waiting),
            Event::Connected { words } => TvTransferEventDto {
                words,
                ..TvTransferEventDto::of(TvEventKind::Connected)
            },
            Event::Progress { done, total } => TvTransferEventDto {
                done: clamp_u64(done),
                total: clamp_u64(total),
                ..TvTransferEventDto::of(TvEventKind::Progress)
            },
        };
        if let Ok(mut f) = cb.lock() {
            f(dto);
        }
    })
}

fn emit_terminal<F>(cb: &Arc<Mutex<F>>, result: Result<TvTransferSummaryDto, TvTransferError>)
where
    F: FnMut(TvTransferEventDto) + Send + 'static,
{
    let dto = match result {
        Ok(summary) => TvTransferEventDto {
            summary: Some(summary),
            ..TvTransferEventDto::of(TvEventKind::Finished)
        },
        Err(error) => TvTransferEventDto::failed(error),
    };
    if let Ok(mut f) = cb.lock() {
        f(dto);
    }
}

/// Runs a prepared send session to completion, emitting events to `on_event`.
pub fn run_send<F>(session_id: u64, stopper_id: u64, on_event: F)
where
    F: FnMut(TvTransferEventDto) + Send + 'static,
{
    let cb = Arc::new(Mutex::new(on_event));
    let Some(prepared) = REGISTRY.take_send(session_id) else {
        emit_terminal(&cb, Err(TvTransferError::other("this send already ran")));
        return;
    };
    let Some(stop) = REGISTRY.get_stopper(stopper_id) else {
        emit_terminal(&cb, Err(TvTransferError::other("invalid stopper handle")));
        return;
    };
    let events = core_events(Arc::clone(&cb));
    let result = RUNTIME.block_on(async move {
        let r = prepared
            .run_with(events, stop)
            .await
            .map_err(TvTransferError::on_send)?;
        Ok(TvTransferSummaryDto {
            files_ok: clamp_usize(r.files_ok),
            files_failed: clamp_usize(r.files_failed),
            bytes: clamp_u64(r.bytes),
            saved: Vec::new(),
            text: None,
        })
    });
    emit_terminal(&cb, result);
}

/// Connects to a sender using `code` and returns the incoming offer awaiting user decision.
pub fn connect_receive(
    server: String,
    code: String,
    privacy: bool,
    stopper_id: u64,
) -> Result<TvIncomingOfferDto, TvTransferError> {
    let stop = REGISTRY
        .get_stopper(stopper_id)
        .ok_or_else(|| TvTransferError::other("invalid stopper handle"))?;
    RUNTIME.block_on(async move {
        let offer = IncomingOffer::connect_with(
            &ReceiveOptions {
                server,
                paths: route(privacy),
            },
            &code,
            &stop,
        )
        .await
        .map_err(TvTransferError::on_connect)?;
        let summary = offer.summary().clone();
        let words = offer.words().to_vec();
        let handle = REGISTRY.insert_offer(offer);
        Ok(TvIncomingOfferDto {
            handle,
            files: clamp_usize(summary.files),
            folders: clamp_usize(summary.dirs),
            total_bytes: clamp_u64(summary.total_size),
            names: summary.top_level,
            words,
            is_text: summary.text,
        })
    })
}

/// Accepts a file offer and writes verified files strictly beneath `destination`.
pub fn accept_offer<F>(offer_id: u64, destination: String, stopper_id: u64, on_event: F)
where
    F: FnMut(TvTransferEventDto) + Send + 'static,
{
    let cb = Arc::new(Mutex::new(on_event));
    let Some(incoming) = REGISTRY.take_offer(offer_id) else {
        emit_terminal(
            &cb,
            Err(TvTransferError::other("this offer was already answered")),
        );
        return;
    };
    let Some(stop) = REGISTRY.get_stopper(stopper_id) else {
        emit_terminal(&cb, Err(TvTransferError::other("invalid stopper handle")));
        return;
    };
    let events = core_events(Arc::clone(&cb));
    let result = RUNTIME.block_on(async move {
        let dest = PathBuf::from(destination);
        std::fs::create_dir_all(&dest)
            .map_err(|e| TvTransferError::from(totaldrop_core::Error::Io(e)))?;
        let r = incoming.accept_with(&dest, events, &stop).await?;
        Ok(TvTransferSummaryDto {
            files_ok: clamp_usize(r.files_ok),
            files_failed: clamp_usize(r.files_failed),
            bytes: clamp_u64(r.bytes),
            saved: r.placed.iter().map(|p| p.display().to_string()).collect(),
            text: None,
        })
    });
    emit_terminal(&cb, result);
}

fn text_summary(text: Option<String>, bytes: u64) -> Result<TvTransferSummaryDto, TvTransferError> {
    match text {
        Some(text) => Ok(TvTransferSummaryDto {
            files_ok: 1,
            files_failed: 0,
            bytes: clamp_u64(bytes),
            saved: Vec::new(),
            text: Some(text),
        }),
        None => Err(TvTransferError {
            kind: TvErrorKind::TextDamaged,
            detail: "the text failed its check".to_owned(),
            cause: String::new(),
        }),
    }
}

/// Accepts an in-memory text note offer without writing to TV storage.
pub fn accept_text<F>(offer_id: u64, stopper_id: u64, on_event: F)
where
    F: FnMut(TvTransferEventDto) + Send + 'static,
{
    let cb = Arc::new(Mutex::new(on_event));
    let Some(incoming) = REGISTRY.take_offer(offer_id) else {
        emit_terminal(
            &cb,
            Err(TvTransferError::other("this offer was already answered")),
        );
        return;
    };
    let Some(stop) = REGISTRY.get_stopper(stopper_id) else {
        emit_terminal(&cb, Err(TvTransferError::other("invalid stopper handle")));
        return;
    };
    let result = RUNTIME.block_on(async move {
        let r = incoming.accept_text_with(&stop).await?;
        text_summary(r.text, r.bytes)
    });
    emit_terminal(&cb, result);
}

/// Declines an incoming offer and notifies the remote peer.
pub fn decline_offer(offer_id: u64) -> Result<(), TvTransferError> {
    let incoming = REGISTRY
        .take_offer(offer_id)
        .ok_or_else(|| TvTransferError::other("this offer was already answered"))?;
    RUNTIME.block_on(async move { Ok(incoming.decline().await?) })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn handle_registry_prevents_double_free_and_forged_ids() {
        let id = new_stopper();
        assert_ne!(id, 0);
        stop_transfer(id);
        dispose_stopper(id);
        dispose_stopper(id);
        stop_transfer(id);
        stop_transfer(0);
        stop_transfer(u64::MAX);
        dispose_send_session(999_999);
        dispose_offer(999_999);

        let res = prepare_send_text(
            default_server().to_owned(),
            "hello".to_owned(),
            false,
            false,
            id,
        );
        assert!(matches!(
            res,
            Err(TvTransferError {
                kind: TvErrorKind::Other,
                ..
            })
        ));
    }

    #[test]
    fn link_code_and_locale_negotiation_follow_core_invariants() {
        assert_eq!(
            code_from_link("https://totaldrop.app/r#7-abandon-ability").as_deref(),
            Some("7-abandon-ability")
        );
        assert_eq!(
            code_from_link("totaldrop://r/7-abandon-ability").as_deref(),
            Some("7-abandon-ability")
        );
        assert_eq!(
            code_from_link("https://totaldrop.app/r?x=1#7-abandon-ability"),
            None
        );
        assert_eq!(
            code_from_link("https://evil.example/r#7-abandon-ability"),
            None
        );
        assert_eq!(
            normalize_code("  7  ABANDON  ability ").as_deref(),
            Some("7-abandon-ability")
        );
        assert_eq!(normalize_code(&"a".repeat(MAX_JNI_LINK_BYTES + 1)), None);

        let negotiated = negotiate_locale(
            &["tr-TR".to_owned(), "en-US".to_owned()],
            &["en".to_owned(), "tr".to_owned()],
        );
        assert_eq!(negotiated.as_deref(), Some("tr"));
    }

    #[test]
    fn bidi_controls_are_unveiled_and_long_text_is_bounded() {
        assert_eq!(
            reveal_controls("invoice\u{202E}fdp.exe"),
            "invoice<U+202E>fdp.exe"
        );
        let shown = shown_text("hello\r\n\u{202E}world");
        assert!(shown.hidden);
        assert!(!shown.short);
        assert_eq!(shown.text, "hello\n<U+202E>world");

        let long = shown_text(&"é".repeat(SHOWN_CHARS + 10));
        assert!(long.short);
        assert_eq!(long.text.chars().count(), SHOWN_CHARS);
    }

    #[test]
    fn error_mapping_and_json_envelope_roundtrip() {
        use totaldrop_core::Error as E;
        assert_eq!(
            TvTransferError::on_connect(E::Rendezvous("unknown nameplate".into())).kind,
            TvErrorKind::CodeNotInUse
        );
        assert_eq!(
            TvTransferError::on_send(E::Rendezvous("mailbox expired".into())).kind,
            TvErrorKind::CodeExpired
        );
        assert_eq!(
            TvTransferError::from(E::Rendezvous(
                "the server address must start with wss://".into()
            ))
            .kind,
            TvErrorKind::BadServer
        );
        assert!(matches!(
            text_summary(None, 42),
            Err(TvTransferError {
                kind: TvErrorKind::TextDamaged,
                ..
            })
        ));

        let json = BridgeResult::<TvSendSessionDto>::to_json(Ok(TvSendSessionDto {
            handle: 7,
            code: "7-harbor-rocket".to_owned(),
            items: 1,
            total_bytes: 512,
        }));
        let decoded: Result<BridgeResult<TvSendSessionDto>, _> = serde_json::from_str(&json);
        assert!(matches!(
            decoded,
            Ok(BridgeResult {
                ok: Some(TvSendSessionDto { handle: 7, .. }),
                err: None,
            })
        ));

        let ev = TvTransferEventDto::failed(TvTransferError::other("boom"));
        assert_eq!(ev.kind, TvEventKind::Failed);
        assert_eq!(ev.error.as_ref().map(|e| e.detail.as_str()), Some("boom"));
    }
}

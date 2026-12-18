// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package app.totaldrop.tv

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.buffer
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.Closeable
import java.text.NumberFormat
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

/**
 * Error categories surfaced by `totaldrop-tv-jni` (`crates/totaldrop-tv-jni`,
 * compiled as `libtotaldrop_app_rust.so`). No protocol or cryptographic
 * decisions happen in Kotlin.
 */
enum class TvErrorKind {
    WrongCode,
    PeerLeft,
    Declined,
    Cancelled,
    Stopped,
    InvalidCode,
    CodeNotInUse,
    CodeExpired,
    BadServer,
    Server,
    Connect,
    InvalidOffer,
    Storage,
    TextDamaged,
    Other,
    ;

    companion object {
        fun fromWire(name: String?): TvErrorKind =
            entries.firstOrNull { it.name == name } ?: Other
    }
}

data class TvTransferError(
    val kind: TvErrorKind,
    val detail: String,
    val errorCause: String = "",
) : Exception(detail)

data class TvTransferSummary(
    val filesOk: Long,
    val filesFailed: Long,
    val bytes: Long,
    val saved: List<String>,
    val text: String?,
)

enum class TvEventKind {
    Waiting,
    Connected,
    Progress,
    Finished,
    Failed,
    ;

    companion object {
        fun fromWire(name: String?): TvEventKind =
            entries.firstOrNull { it.name == name } ?: Failed
    }
}

data class TvTransferEvent(
    val kind: TvEventKind,
    val words: List<String> = emptyList(),
    val done: Long = 0L,
    val total: Long = 0L,
    val summary: TvTransferSummary? = null,
    val error: TvTransferError? = null,
)

data class TvShownText(
    val text: String,
    val short: Boolean,
    val hidden: Boolean,
)

/**
 * Opaque handle to a Rust `Stop` (`totaldrop_core::Stop`) stored inside the
 * safe monotonic `u64` handle registry of `totaldrop-tv-jni`.
 */
class TvStopperHandle internal constructor(
    internal val ptr: Long,
    private val onStop: (Long) -> Unit,
    private val onDispose: (Long) -> Unit,
) : Closeable {
    private val closed = AtomicBoolean(false)

    fun stop() {
        if (!closed.get() && ptr != 0L) {
            onStop(ptr)
        }
    }

    override fun close() {
        if (closed.compareAndSet(false, true) && ptr != 0L) {
            onDispose(ptr)
        }
    }
}

/**
 * Opaque handle to a prepared Rust `PreparedSend`.
 */
data class TvSendSession(
    internal val handle: Long,
    val code: String,
    val items: Long,
    val totalBytes: Long,
) {
    /** Splits `7-harbor-rocket` into `["7", "harbor", "rocket"]` for 10-foot display pills. */
    val segments: List<String>
        get() = code.split('-').filter { it.isNotEmpty() }

    /**
     * Fragment-isolated pairing URL (#445, T19): the transfer secret stays after `#`
     * so it is never transmitted in an HTTP request to `totaldrop.app`.
     */
    val pairingUrl: String
        get() = "https://totaldrop.app/r#$code"
}

/**
 * Opaque handle to an incoming Rust `IncomingOffer` awaiting user confirmation.
 */
data class TvIncomingOffer(
    internal val handle: Long,
    val files: Long,
    val folders: Long,
    val totalBytes: Long,
    val names: List<String>,
    val words: List<String>,
    val isText: Boolean,
)

/**
 * Thin Kotlin interface over `totaldrop-tv-jni` (`libtotaldrop_app_rust.so`).
 * All CPace key agreement, ML-KEM-768 hybrid post-quantum handshakes, ChaCha20-Poly1305
 * chunk verification, transfer-code parsing, and BiDi control-character unveiling
 * execute inside the Rust core.
 */
interface TotalDropRustBridge {
    fun defaultServer(): String
    fun maxTextBytes(): Long
    fun normalizeCode(input: String): String?
    fun codeFromLink(link: String): String?
    fun revealControls(name: String): String
    fun shownText(text: String): TvShownText
    fun negotiateLocale(preferences: List<String>, available: List<String>): String?
    fun newStopper(): TvStopperHandle
    fun disposeSendSession(session: TvSendSession) {}
    fun disposeOffer(offer: TvIncomingOffer) {}

    suspend fun prepareSend(
        server: String,
        paths: List<String>,
        strong: Boolean,
        privacy: Boolean,
        stopper: TvStopperHandle,
    ): Result<TvSendSession>

    suspend fun prepareSendText(
        server: String,
        text: String,
        strong: Boolean,
        privacy: Boolean,
        stopper: TvStopperHandle,
    ): Result<TvSendSession>

    fun runSend(
        session: TvSendSession,
        stopper: TvStopperHandle,
    ): Flow<TvTransferEvent>

    suspend fun connectReceive(
        server: String,
        code: String,
        privacy: Boolean,
        stopper: TvStopperHandle,
    ): Result<TvIncomingOffer>

    fun acceptOffer(
        offer: TvIncomingOffer,
        destination: String,
        stopper: TvStopperHandle,
    ): Flow<TvTransferEvent>

    fun acceptText(
        offer: TvIncomingOffer,
        stopper: TvStopperHandle,
    ): Flow<TvTransferEvent>

    suspend fun declineOffer(offer: TvIncomingOffer): Result<Unit>
}

/**
 * Callback interface invoked from `totaldrop-tv-jni` as Rust emits JSON-encoded events.
 * Preserved by `ui-android-tv/proguard-rules.pro`.
 */
interface TvNativeEventSink {
    fun onEventJson(json: String)
}

/**
 * Pure-Kotlin JSON codec matching `crates/totaldrop-tv-jni/src/bridge.rs`.
 */
internal object TvBridgeJson {
    fun parseShownText(json: String): TvShownText {
        val obj = JSONObject(json)
        return TvShownText(
            text = obj.optString("text", ""),
            short = obj.optBoolean("short", false),
            hidden = obj.optBoolean("hidden", false),
        )
    }

    fun parseSendSessionResult(json: String): Result<TvSendSession> =
        parseEnvelope(json) { ok ->
            TvSendSession(
                handle = ok.getLong("handle"),
                code = ok.getString("code"),
                items = ok.optLong("items", 0L),
                totalBytes = ok.optLong("totalBytes", 0L),
            )
        }

    fun parseIncomingOfferResult(json: String): Result<TvIncomingOffer> =
        parseEnvelope(json) { ok ->
            TvIncomingOffer(
                handle = ok.getLong("handle"),
                files = ok.optLong("files", 0L),
                folders = ok.optLong("folders", 0L),
                totalBytes = ok.optLong("totalBytes", 0L),
                names = ok.optJSONArray("names").toStringList(),
                words = ok.optJSONArray("words").toStringList(),
                isText = ok.optBoolean("isText", false),
            )
        }

    fun parseUnitResult(json: String): Result<Unit> =
        runCatching {
            val env = JSONObject(json)
            if (env.has("err") && !env.isNull("err")) {
                return Result.failure(parseError(env.getJSONObject("err")))
            }
            Unit
        }.recoverCatching { err ->
            if (err is TvTransferError) throw err
            throw TvTransferError(TvErrorKind.Other, err.message ?: "Malformed bridge response")
        }

    fun parseEvent(json: String): TvTransferEvent {
        val obj = JSONObject(json)
        val kind = TvEventKind.fromWire(obj.optString("kind"))
        val summary = obj.optJSONObject("summary")?.let { s ->
            TvTransferSummary(
                filesOk = s.optLong("filesOk", 0L),
                filesFailed = s.optLong("filesFailed", 0L),
                bytes = s.optLong("bytes", 0L),
                saved = s.optJSONArray("saved").toStringList(),
                text = if (s.has("text") && !s.isNull("text")) s.getString("text") else null,
            )
        }
        val error = obj.optJSONObject("error")?.let(::parseError)
        return TvTransferEvent(
            kind = kind,
            words = obj.optJSONArray("words").toStringList(),
            done = obj.optLong("done", 0L),
            total = obj.optLong("total", 0L),
            summary = summary,
            error = error,
        )
    }

    private fun parseError(obj: JSONObject): TvTransferError = TvTransferError(
        kind = TvErrorKind.fromWire(obj.optString("kind")),
        detail = obj.optString("detail", ""),
        errorCause = obj.optString("cause", ""),
    )

    private inline fun <T> parseEnvelope(json: String, decodeOk: (JSONObject) -> T): Result<T> =
        runCatching {
            val env = JSONObject(json)
            if (env.has("err") && !env.isNull("err")) {
                return Result.failure(parseError(env.getJSONObject("err")))
            }
            decodeOk(env.getJSONObject("ok"))
        }.recoverCatching { err ->
            if (err is TvTransferError) throw err
            throw TvTransferError(TvErrorKind.Other, err.message ?: "Malformed bridge response")
        }

    private fun JSONArray?.toStringList(): List<String> {
        if (this == null) return emptyList()
        return buildList(length()) {
            for (i in 0 until length()) {
                add(optString(i, ""))
            }
        }
    }
}

/**
 * Production JNI bridge binding strictly to `libtotaldrop_app_rust.so`
 * built from `crates/totaldrop-tv-jni`.
 */
class NativeTotalDropRustBridge : TotalDropRustBridge {
    init {
        ensureLoaded()
    }

    override fun defaultServer(): String =
        if (nativeAvailable) nativeDefaultServer() else DEFAULT_RENDEZVOUS_SERVER

    override fun maxTextBytes(): Long =
        if (nativeAvailable) nativeMaxTextBytes() else 1_048_576L

    override fun normalizeCode(input: String): String? =
        if (nativeAvailable) nativeNormalizeCode(input) else null

    override fun codeFromLink(link: String): String? =
        if (nativeAvailable) nativeCodeFromLink(link) else null

    override fun revealControls(name: String): String =
        if (nativeAvailable) nativeRevealControls(name) else revealControlsFallback(name)

    override fun shownText(text: String): TvShownText =
        if (nativeAvailable) {
            runCatching { TvBridgeJson.parseShownText(nativeShownTextJson(text)) }
                .getOrElse { fallbackShownText(text) }
        } else {
            fallbackShownText(text)
        }

    override fun negotiateLocale(preferences: List<String>, available: List<String>): String? =
        if (nativeAvailable) {
            nativeNegotiateLocaleJson(JSONArray(preferences).toString(), JSONArray(available).toString())
        } else {
            null
        }

    override fun newStopper(): TvStopperHandle {
        if (!nativeAvailable) {
            return TvStopperHandle(0L, {}, {})
        }
        val ptr = nativeNewStopper()
        return TvStopperHandle(
            ptr = ptr,
            onStop = ::nativeStopTransfer,
            onDispose = ::nativeDisposeStopper,
        )
    }

    override fun disposeSendSession(session: TvSendSession) {
        if (nativeAvailable && session.handle != 0L) {
            nativeDisposeSendSession(session.handle)
        }
    }

    override fun disposeOffer(offer: TvIncomingOffer) {
        if (nativeAvailable && offer.handle != 0L) {
            nativeDisposeOffer(offer.handle)
        }
    }

    override suspend fun prepareSend(
        server: String,
        paths: List<String>,
        strong: Boolean,
        privacy: Boolean,
        stopper: TvStopperHandle,
    ): Result<TvSendSession> = runCancellableRegistration(onDispose = ::disposeSendSession) {
        ensureBridgeReady {
            val json = nativePrepareSendJson(
                server = server,
                pathsJson = JSONArray(paths).toString(),
                strong = strong,
                privacy = privacy,
                stopperId = stopper.ptr,
            )
            TvBridgeJson.parseSendSessionResult(json).getOrThrow()
        }
    }

    override suspend fun prepareSendText(
        server: String,
        text: String,
        strong: Boolean,
        privacy: Boolean,
        stopper: TvStopperHandle,
    ): Result<TvSendSession> = runCancellableRegistration(onDispose = ::disposeSendSession) {
        ensureBridgeReady {
            val json = nativePrepareSendTextJson(
                server = server,
                text = text,
                strong = strong,
                privacy = privacy,
                stopperId = stopper.ptr,
            )
            TvBridgeJson.parseSendSessionResult(json).getOrThrow()
        }
    }

    override fun runSend(
        session: TvSendSession,
        stopper: TvStopperHandle,
    ): Flow<TvTransferEvent> = streamEvents { sink ->
        nativeRunSend(session.handle, stopper.ptr, sink)
    }

    override suspend fun connectReceive(
        server: String,
        code: String,
        privacy: Boolean,
        stopper: TvStopperHandle,
    ): Result<TvIncomingOffer> = runCancellableRegistration(onDispose = ::disposeOffer) {
        ensureBridgeReady {
            val json = nativeConnectReceiveJson(
                server = server,
                code = code,
                privacy = privacy,
                stopperId = stopper.ptr,
            )
            TvBridgeJson.parseIncomingOfferResult(json).getOrThrow()
        }
    }

    override fun acceptOffer(
        offer: TvIncomingOffer,
        destination: String,
        stopper: TvStopperHandle,
    ): Flow<TvTransferEvent> = streamEvents { sink ->
        nativeAcceptOffer(offer.handle, destination, stopper.ptr, sink)
    }

    override fun acceptText(
        offer: TvIncomingOffer,
        stopper: TvStopperHandle,
    ): Flow<TvTransferEvent> = streamEvents { sink ->
        nativeAcceptText(offer.handle, stopper.ptr, sink)
    }

    override suspend fun declineOffer(offer: TvIncomingOffer): Result<Unit> =
        withContext(Dispatchers.IO) {
            ensureBridgeReady {
                val json = nativeDeclineOfferJson(offer.handle)
                TvBridgeJson.parseUnitResult(json).getOrThrow()
            }
        }

    private fun fallbackShownText(text: String): TvShownText {
        val normalized = text.replace("\r\n", "\n")
        val revealed = revealControlsFallback(normalized)
        val truncated = if (revealed.length > SHOWN_CHARS_LIMIT) {
            revealed.substring(0, SHOWN_CHARS_LIMIT)
        } else {
            revealed
        }
        return TvShownText(
            text = truncated,
            short = revealed.length > SHOWN_CHARS_LIMIT,
            hidden = revealed != normalized,
        )
    }

    private inline fun <T> ensureBridgeReady(block: () -> T): Result<T> {
        if (!nativeAvailable) {
            return Result.failure(
                TvTransferError(
                    kind = TvErrorKind.Other,
                    detail = "Native library totaldrop_app_rust is not packaged in jniLibs for this ABI.",
                ),
            )
        }
        return runCatching(block).recoverCatching { err ->
            if (err is TvTransferError) throw err
            throw TvTransferError(TvErrorKind.Other, err.message ?: "Native bridge failure")
        }
    }

    private fun streamEvents(block: (TvNativeEventSink) -> Unit): Flow<TvTransferEvent> =
        streamEventsWith(nativeAvailable, block)

    companion object {
        private const val DEFAULT_RENDEZVOUS_SERVER = "wss://rendezvous.totaldrop.app"
        private const val SHOWN_CHARS_LIMIT = 16 * 1024

        @Volatile
        private var nativeAvailable: Boolean = false
        private val loadAttempted = AtomicBoolean(false)

        fun ensureLoaded() {
            if (!loadAttempted.compareAndSet(false, true)) return
            // Strictly load totaldrop_app_rust (crates/totaldrop-tv-jni); never fall back to
            // Flutter's rust_lib_totaldrop which does not export Android TV JNI symbols.
            nativeAvailable = tryLoad("totaldrop_app_rust")
        }

        private fun tryLoad(libName: String): Boolean =
            try {
                System.loadLibrary(libName)
                true
            } catch (_: UnsatisfiedLinkError) {
                false
            }

        /**
         * Executes a blocking native registration call on [dispatcher], capturing any
         * successfully registered handle before `withContext` checks cancellation so
         * cancellation racing with native completion disposes the handle and rethrows.
         */
        internal suspend fun <T> runCancellableRegistration(
            dispatcher: CoroutineDispatcher = Dispatchers.IO,
            onDispose: (T) -> Unit,
            block: () -> Result<T>,
        ): Result<T> {
            val registered = AtomicReference<T?>(null)
            return try {
                withContext(dispatcher) {
                    val result = block()
                    result.onSuccess { registered.set(it) }
                    result
                }
            } catch (ce: CancellationException) {
                registered.getAndSet(null)?.let(onDispose)
                throw ce
            }
        }

        internal fun streamEventsWith(
            isNativeAvailable: Boolean,
            block: (TvNativeEventSink) -> Unit,
        ): Flow<TvTransferEvent> =
            callbackFlow {
                if (!isNativeAvailable) {
                    trySendBlocking(
                        TvTransferEvent(
                            kind = TvEventKind.Failed,
                            error = TvTransferError(
                                kind = TvErrorKind.Other,
                                detail = "Native library totaldrop_app_rust is not packaged in jniLibs for this ABI.",
                            ),
                        ),
                    )
                    close()
                    return@callbackFlow
                }
                val terminalEmitted = AtomicBoolean(false)
                val sink = object : TvNativeEventSink {
                    override fun onEventJson(json: String) {
                        val event = runCatching { TvBridgeJson.parseEvent(json) }
                            .getOrElse { err ->
                                TvTransferEvent(
                                    kind = TvEventKind.Failed,
                                    error = TvTransferError(
                                        kind = TvErrorKind.Other,
                                        detail = err.message ?: "Malformed bridge event",
                                    ),
                                )
                            }
                        val isTerminal = event.kind == TvEventKind.Finished || event.kind == TvEventKind.Failed
                        if (isTerminal) {
                            if (terminalEmitted.compareAndSet(false, true)) {
                                trySendBlocking(event)
                            }
                        } else if (!terminalEmitted.get()) {
                            trySend(event)
                        }
                    }
                }
                try {
                    withContext(Dispatchers.IO) {
                        block(sink)
                    }
                } catch (err: Throwable) {
                    if (terminalEmitted.compareAndSet(false, true)) {
                        trySendBlocking(
                            TvTransferEvent(
                                kind = TvEventKind.Failed,
                                error = (err as? TvTransferError)
                                    ?: TvTransferError(TvErrorKind.Other, err.message.orEmpty()),
                            ),
                        )
                    }
                } finally {
                    if (terminalEmitted.compareAndSet(false, true)) {
                        trySendBlocking(
                            TvTransferEvent(
                                kind = TvEventKind.Failed,
                                error = TvTransferError(
                                    kind = TvErrorKind.Other,
                                    detail = "Native transfer stream ended without a terminal event.",
                                ),
                            ),
                        )
                    }
                    close()
                }
                awaitClose { }
            }.buffer(Channel.UNLIMITED)

        /** Defensive display sanitizer used only if JNI failed to load; names BiDi/control chars. */
        internal fun revealControlsFallback(input: String): String = buildString(input.length) {
            input.codePoints().forEach { cp ->
                val keepJoiner = cp == 0x200C || cp == 0x200D
                val isHidden = !keepJoiner && (
                    cp in 0xFDD0..0xFDEF ||
                        (cp and 0xFFFE) == 0xFFFE ||
                        when (Character.getType(cp).toByte()) {
                            Character.CONTROL,
                            Character.FORMAT,
                            Character.LINE_SEPARATOR,
                            Character.PARAGRAPH_SEPARATOR,
                            -> true
                            else -> false
                        }
                    )
                if (isHidden && cp != '\n'.code && cp != '\t'.code) {
                    append(String.format(Locale.ROOT, "<U+%04X>", cp))
                } else {
                    appendCodePoint(cp)
                }
            }
        }

        @JvmStatic
        private external fun nativeDefaultServer(): String

        @JvmStatic
        private external fun nativeMaxTextBytes(): Long

        @JvmStatic
        private external fun nativeNormalizeCode(input: String): String?

        @JvmStatic
        private external fun nativeCodeFromLink(link: String): String?

        @JvmStatic
        private external fun nativeRevealControls(name: String): String

        @JvmStatic
        private external fun nativeShownTextJson(text: String): String

        @JvmStatic
        private external fun nativeNegotiateLocaleJson(
            preferencesJson: String,
            availableJson: String,
        ): String?

        @JvmStatic
        private external fun nativeNewStopper(): Long

        @JvmStatic
        private external fun nativeStopTransfer(stopperId: Long)

        @JvmStatic
        private external fun nativeDisposeStopper(stopperId: Long)

        @JvmStatic
        private external fun nativeDisposeSendSession(sessionId: Long)

        @JvmStatic
        private external fun nativeDisposeOffer(offerId: Long)

        @JvmStatic
        private external fun nativePrepareSendJson(
            server: String,
            pathsJson: String,
            strong: Boolean,
            privacy: Boolean,
            stopperId: Long,
        ): String

        @JvmStatic
        private external fun nativePrepareSendTextJson(
            server: String,
            text: String,
            strong: Boolean,
            privacy: Boolean,
            stopperId: Long,
        ): String

        @JvmStatic
        private external fun nativeRunSend(
            sessionId: Long,
            stopperId: Long,
            sink: TvNativeEventSink,
        )

        @JvmStatic
        private external fun nativeConnectReceiveJson(
            server: String,
            code: String,
            privacy: Boolean,
            stopperId: Long,
        ): String

        @JvmStatic
        private external fun nativeAcceptOffer(
            offerId: Long,
            destination: String,
            stopperId: Long,
            sink: TvNativeEventSink,
        )

        @JvmStatic
        private external fun nativeAcceptText(
            offerId: Long,
            stopperId: Long,
            sink: TvNativeEventSink,
        )

        @JvmStatic
        private external fun nativeDeclineOfferJson(offerId: Long): String
    }
}

/**
 * Formats transfer completion percentages according to #483 and ADR 0008:
 * - Rounds strictly DOWN (`(done * 100) / total`) so `995 / 1000` reads `99%`, never `100%` early.
 * - Uses the device's regional `Locale` for percent symbol placement and numeral script.
 * - Returns both the localized label and the integer value for TalkBack `stateDescription` parity.
 */
data class FloorPercent(
    val wholePercent: Int,
    val regionalLabel: String,
)

fun computeFloorPercent(
    done: Long,
    total: Long,
    regionLocale: Locale = Locale.getDefault(Locale.Category.FORMAT),
): FloorPercent {
    val clampedPercent = when {
        total <= 0L || done <= 0L -> 0
        done >= total -> 100
        else -> ((done.coerceAtMost(Long.MAX_VALUE / 100L) * 100L) / total).toInt().coerceIn(0, 99)
    }
    val formatter = NumberFormat.getPercentInstance(regionLocale).apply {
        maximumFractionDigits = 0
        minimumFractionDigits = 0
    }
    return FloorPercent(
        wholePercent = clampedPercent,
        regionalLabel = formatter.format(clampedPercent / 100.0),
    )
}

/**
 * Formats byte counts in SI decimal units matching `totaldrop_l10n::Strings::bytes`.
 */
fun formatSiBytes(bytes: Long, regionLocale: Locale = Locale.getDefault(Locale.Category.FORMAT)): String {
    if (bytes < 1000L) return "$bytes B"
    val units = arrayOf("kB", "MB", "GB", "TB")
    var value = bytes.toDouble() / 1000.0
    var unitIndex = 0
    while (value >= 999.5 && unitIndex < units.lastIndex) {
        value /= 1000.0
        unitIndex++
    }
    val nf = NumberFormat.getNumberInstance(regionLocale).apply {
        if (value < 10.0) {
            minimumFractionDigits = 1
            maximumFractionDigits = 1
        } else {
            minimumFractionDigits = 0
            maximumFractionDigits = 0
        }
    }
    return "${nf.format(value)} ${units[unitIndex]}"
}

/**
 * Offline vector QR code rendered directly onto a Compose `Canvas` for 10-foot scanning
 * across a living room on 1080p and 4K televisions. Uses quiet-zone framing and high
 * contrast (`Color.White` card + `Color.Black` modules) regardless of TV dark/light mode.
 */
@Composable
fun TvQrPairingCard(
    content: String,
    accessibilityLabel: String,
    modifier: Modifier = Modifier,
    size: Dp = 240.dp,
) {
    val matrix = remember(content) {
        val hints = mapOf(
            EncodeHintType.ERROR_CORRECTION to ErrorCorrectionLevel.M,
            EncodeHintType.CHARACTER_SET to "UTF-8",
            EncodeHintType.MARGIN to 1,
        )
        QRCodeWriter().encode(content, BarcodeFormat.QR_CODE, 0, 0, hints)
    }

    Box(
        modifier = modifier
            .size(size)
            .clip(RoundedCornerShape(20.dp))
            .background(Color.White)
            .padding(16.dp)
            .semantics { contentDescription = accessibilityLabel },
    ) {
        Canvas(modifier = Modifier.size(size - 32.dp)) {
            val cols = matrix.width.coerceAtLeast(1)
            val rows = matrix.height.coerceAtLeast(1)
            val cellW = this.size.width / cols
            val cellH = this.size.height / rows
            for (y in 0 until rows) {
                for (x in 0 until cols) {
                    if (matrix.get(x, y)) {
                        drawRect(
                            color = Color.Black,
                            topLeft = Offset(x * cellW, y * cellH),
                            size = Size(cellW + 0.5f, cellH + 0.5f),
                        )
                    }
                }
            }
        }
    }
}

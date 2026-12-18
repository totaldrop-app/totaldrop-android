// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package app.totaldrop.tv

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Locale
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

class TvFloorPercentAndBridgeTest {
    @Test
    fun `floor percent never rounds 99_5 percent up to 100 percent early`() {
        val almostDone = computeFloorPercent(done = 995L, total = 1000L, regionLocale = Locale.US)
        assertEquals(99, almostDone.wholePercent)
        assertEquals("99%", almostDone.regionalLabel)

        val finished = computeFloorPercent(done = 1000L, total = 1000L, regionLocale = Locale.US)
        assertEquals(100, finished.wholePercent)
        assertEquals("100%", finished.regionalLabel)
    }

    @Test
    fun `floor percent follows the device region format`() {
        val tr = Locale.forLanguageTag("tr-TR")
        assertEquals("%50", computeFloorPercent(1L, 2L, tr).regionalLabel)
        assertEquals("50%", computeFloorPercent(1L, 2L, Locale.US).regionalLabel)
    }

    @Test
    fun `pairing URL keeps the transfer secret inside the URL fragment`() {
        val session = TvSendSession(
            handle = 1L,
            code = "7-harbor-rocket",
            items = 2L,
            totalBytes = 4096L,
        )
        assertEquals(listOf("7", "harbor", "rocket"), session.segments)
        assertEquals("https://totaldrop.app/r#7-harbor-rocket", session.pairingUrl)
        assertTrue(session.pairingUrl.contains("#7-harbor-rocket"))
    }

    @Test
    fun `JSON bridge codec decodes send session, offer, events, and errors`() {
        val sendRes = TvBridgeJson.parseSendSessionResult(
            """{"ok":{"handle":42,"code":"7-harbor-rocket","items":2,"totalBytes":1024}}""",
        )
        assertTrue(sendRes.isSuccess)
        val session = sendRes.getOrThrow()
        assertEquals(42L, session.handle)
        assertEquals("7-harbor-rocket", session.code)

        val offerRes = TvBridgeJson.parseIncomingOfferResult(
            """{"ok":{"handle":9,"files":1,"folders":0,"totalBytes":512,"names":["a.txt"],"words":["one","two","three","four"],"isText":false}}""",
        )
        assertTrue(offerRes.isSuccess)
        assertEquals(listOf("one", "two", "three", "four"), offerRes.getOrThrow().words)

        val errRes = TvBridgeJson.parseSendSessionResult(
            """{"err":{"kind":"CodeExpired","detail":"expired","cause":"TimedOut"}}""",
        )
        assertTrue(errRes.isFailure)
        val err = errRes.exceptionOrNull() as? TvTransferError
        assertNotNull(err)
        assertEquals(TvErrorKind.CodeExpired, err?.kind)
        assertEquals("TimedOut", err?.errorCause)

        val finished = TvBridgeJson.parseEvent(
            """{"kind":"Finished","words":[],"done":0,"total":0,"summary":{"filesOk":1,"filesFailed":0,"bytes":512,"saved":["/tmp/a.txt"],"text":null}}""",
        )
        assertEquals(TvEventKind.Finished, finished.kind)
        assertEquals(1L, finished.summary?.filesOk)
    }

    @Test
    fun `fallback BiDi control sanitizer reveals RLO override`() {
        val sanitized = NativeTotalDropRustBridge.revealControlsFallback("invoice\u202Efdp.exe")
        assertEquals("invoice<U+202E>fdp.exe", sanitized)
        assertFalse(sanitized.contains('\u202E'))
    }

    @Test
    fun `streamEventsWith guarantees terminal Failed event when native returns without emitting`() = runTest {
        val events = NativeTotalDropRustBridge.streamEventsWith(isNativeAvailable = true) { _ ->
            // Native exits early without emitting Finished or Failed.
        }.toList()
        assertEquals(1, events.size)
        assertEquals(TvEventKind.Failed, events.single().kind)
    }

    @Test
    fun `streamEventsWith delivers burst progress and terminal Finished event without dropping`() = runTest {
        val events = NativeTotalDropRustBridge.streamEventsWith(isNativeAvailable = true) { sink ->
            for (i in 1..200) {
                sink.onEventJson("""{"kind":"Progress","words":[],"done":$i,"total":200}""")
            }
            sink.onEventJson(
                """{"kind":"Finished","words":[],"done":200,"total":200,"summary":{"filesOk":1,"filesFailed":0,"bytes":200,"saved":[],"text":"hi"}}""",
            )
        }.toList()
        assertEquals(201, events.size)
        assertEquals(TvEventKind.Finished, events.last().kind)
        assertEquals("hi", events.last().summary?.text)
    }

    @Test
    fun `runCancellableRegistration disposes handle when cancelled during IO completion`() = runTest {
        val disposed = CopyOnWriteArrayList<Long>()
        val started = CountDownLatch(1)
        val allowFinish = CountDownLatch(1)
        val job = launch(Dispatchers.Default) {
            NativeTotalDropRustBridge.runCancellableRegistration(
                dispatcher = Dispatchers.IO,
                onDispose = { disposed.add(it) },
            ) {
                started.countDown()
                allowFinish.await()
                Result.success(99L)
            }
        }
        try {
            assertTrue(started.await(5, TimeUnit.SECONDS))
            job.cancel()
        } finally {
            allowFinish.countDown()
        }
        job.join()
        assertEquals(listOf(99L), disposed)
    }

    @Test
    fun `streamEventsWith drops nonterminal events arriving after terminal event`() = runTest {
        val events = NativeTotalDropRustBridge.streamEventsWith(isNativeAvailable = true) { sink ->
            sink.onEventJson("""{"kind":"Progress","words":[],"done":10,"total":100}""")
            sink.onEventJson("""{"kind":"Failed","words":[],"error":{"kind":"Other","detail":"stopped"}}""")
            sink.onEventJson("""{"kind":"Progress","words":[],"done":50,"total":100}""")
        }.toList()
        assertEquals(listOf(TvEventKind.Progress, TvEventKind.Failed), events.map { it.kind })
    }

    @Test
    fun `runCancellableRegistration preserves handle on normal completion`() = runTest {
        val disposed = CopyOnWriteArrayList<Long>()
        val result = NativeTotalDropRustBridge.runCancellableRegistration(
            dispatcher = Dispatchers.IO,
            onDispose = { disposed.add(it) },
        ) {
            Result.success(77L)
        }
        assertEquals(Result.success(77L), result)
        assertTrue(disposed.isEmpty())
    }
}

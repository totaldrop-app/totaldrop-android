// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package app.totaldrop.totaldrop

import java.nio.file.Files
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class DownloadsStorageTest {
    @Test
    fun scannablePathsCollectsFilesAndExpandsDirectories() {
        val root = Files.createTempDirectory("totaldrop-scan-test").toFile()
        try {
            val single = root.resolve("photo.jpg").apply { writeText("img") }
            val folder = root.resolve("album").apply { mkdirs() }
            val nestedA = folder.resolve("a.png").apply { writeText("a") }
            val nestedB = folder.resolve("sub").apply { mkdirs() }
                .resolve("b.mp4").apply { writeText("b") }
            val missing = root.resolve("missing.pdf")

            val result = DownloadsStorage.scannablePaths(
                listOf(
                    single.path,
                    single.path, // duplicate ignored
                    folder.path,
                    missing.path,
                    "relative/path.txt",
                    "   ",
                    null,
                    42,
                ),
            )

            assertEquals(
                setOf(single.path, nestedA.path, nestedB.path),
                result.toSet(),
            )
            assertEquals(3, result.size)
        } finally {
            root.deleteRecursively()
        }
    }

    @Test
    fun scannablePathsHonorsLimitAndEmptyInput() {
        assertArrayEquals(emptyArray<String>(), DownloadsStorage.scannablePaths(null))
        assertArrayEquals(emptyArray<String>(), DownloadsStorage.scannablePaths(emptyList<String>()))

        val root = Files.createTempDirectory("totaldrop-scan-limit").toFile()
        try {
            val files = (1..5).map { idx ->
                root.resolve("f$idx.txt").apply { writeText("$idx") }.path
            }
            val capped = DownloadsStorage.scannablePaths(files, limit = 2)
            assertEquals(2, capped.size)
        } finally {
            root.deleteRecursively()
        }
    }

    @Test
    fun scannablePathsRejectsSymlinksAndPathsOutsideAllowedRoots() {
        val base = Files.createTempDirectory("totaldrop-scan-roots")
        val allowed = base.resolve("TotalDrop").also { Files.createDirectories(it) }
        val outside = base.resolve("outside").also { Files.createDirectories(it) }
        try {
            val realInside = allowed.resolve("ok.jpg").also { Files.writeString(it, "ok") }
            val realOutside = outside.resolve("secret.txt").also { Files.writeString(it, "secret") }
            val fileLink = allowed.resolve("link.txt")
            Files.createSymbolicLink(fileLink, realOutside)
            val dirLink = allowed.resolve("dirlink")
            Files.createSymbolicLink(dirLink, outside)
            val selfLoop = allowed.resolve("loop")
            Files.createSymbolicLink(selfLoop, allowed)

            val result = DownloadsStorage.scannablePaths(
                listOf(allowed.toString(), fileLink.toString(), dirLink.toString(), realOutside.toString()),
                allowedRoots = listOf(allowed),
            )

            assertEquals(setOf(realInside.toRealPath().toString()), result.toSet())
        } finally {
            base.toFile().deleteRecursively()
        }
    }

    @Test
    fun scannablePathsRejectsSymlinkedAllowedRoot() {
        val base = Files.createTempDirectory("totaldrop-scan-symlink-root")
        val outside = base.resolve("outside").also { Files.createDirectories(it) }
        val rootLink = base.resolve("TotalDrop")
        try {
            val secret = outside.resolve("secret.txt").also { Files.writeString(it, "secret") }
            Files.createSymbolicLink(rootLink, outside)

            val result = DownloadsStorage.scannablePaths(
                listOf(rootLink.toString(), rootLink.resolve("secret.txt").toString(), secret.toString()),
                allowedRoots = listOf(rootLink),
            )

            assertArrayEquals(emptyArray<String>(), result)
        } finally {
            base.toFile().deleteRecursively()
        }
    }

    @Test
    fun scannablePathsStopsAtGhostPathBudget() {
        val base = Files.createTempDirectory("totaldrop-scan-ghost-budget")
        val allowed = base.resolve("TotalDrop").also { Files.createDirectories(it) }
        try {
            val trailing = allowed.resolve("after_budget.txt").also { Files.writeString(it, "ok") }
            val paths = MutableList(DownloadsStorage.MAX_VISITED_FLOOR) { idx ->
                allowed.resolve("missing_$idx.txt").toString()
            }
            paths.add(trailing.toString())

            val result = DownloadsStorage.scannablePaths(
                paths,
                limit = 1,
                allowedRoots = listOf(allowed),
            )

            assertArrayEquals(emptyArray<String>(), result)
        } finally {
            base.toFile().deleteRecursively()
        }
    }
}

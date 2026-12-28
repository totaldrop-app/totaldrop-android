// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package app.totaldrop.totaldrop

import android.content.Context
import android.media.MediaScannerConnection
import android.os.Environment
import java.io.IOException
import java.nio.file.FileVisitOption
import java.nio.file.FileVisitResult
import java.nio.file.Files
import java.nio.file.LinkOption
import java.nio.file.Path
import java.nio.file.SimpleFileVisitor
import java.nio.file.attribute.BasicFileAttributes
import java.util.EnumSet
import java.util.concurrent.Executors

/**
 * Public `Downloads` path lookup and `MediaStore` indexing for received files
 * (#592).
 *
 * Secondary users and Android Work Profiles mount shared storage under
 * `/storage/emulated/<userId>/Download` rather than user `0`. Querying
 * [Environment.getExternalStoragePublicDirectory] returns the active user's
 * public `Downloads` directory, and [scanSaved] notifies `MediaStore` off the
 * UI thread so files written by the Rust core appear immediately in Gallery
 * and the system Files app's Recent view.
 */
object DownloadsStorage {
    internal const val MAX_SCAN_DEPTH = 32
    internal const val MAX_VISITED_FLOOR = 4_096
    internal const val MAX_VISITED_CEILING = 65_536

    private val scanner = Executors.newSingleThreadExecutor { runnable ->
        Thread(runnable, "totaldrop-media-scan").apply { isDaemon = true }
    }

    /** The active Android user's public `Downloads` folder, or null if unavailable. */
    fun publicDownloadsDir(): String? =
        Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
            ?.path
            ?.takeIf { it.isNotEmpty() }

    private fun canonicalReceiveRoots(app: Context): List<Path> =
        listOfNotNull(
            publicDownloadsDir()?.let { Path.of(it, "TotalDrop") },
            app.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS)?.toPath()?.resolve("TotalDrop"),
            app.getExternalFilesDir(null)?.toPath()?.resolve("TotalDrop"),
        )

    private fun hasSymlinkBelow(root: Path, candidate: Path): Boolean {
        val normRoot = root.normalize()
        val normCandidate = candidate.normalize()
        if (!normCandidate.startsWith(normRoot)) return true
        val rel = normRoot.relativize(normCandidate)
        var current = normRoot
        for (segment in rel) {
            current = current.resolve(segment)
            if (Files.isSymbolicLink(current)) return true
        }
        return false
    }

    /**
     * Collects existing regular file paths from [paths] (expanding received
     * directories up to [limit] files) without following symlinks, bounded by
     * [MAX_SCAN_DEPTH] and a visited-entry ceiling. When [allowedRoots] is
     * provided, every root and traversed path must stay canonically beneath
     * one of those directories.
     */
    internal fun scannablePaths(
        paths: List<*>?,
        limit: Int = SharedFiles.MAX_FILES,
        allowedRoots: List<Path>? = null,
    ): Array<String> {
        if (paths.isNullOrEmpty() || limit <= 0) return emptyArray()
        val rootPairs: List<Pair<Path, Path>>? = allowedRoots?.mapNotNull { root ->
            val normRoot = root.normalize()
            if (Files.isSymbolicLink(root) || Files.isSymbolicLink(normRoot)) {
                return@mapNotNull null
            }
            val real = runCatching { root.toRealPath() }.getOrNull() ?: return@mapNotNull null
            normRoot to real
        }
        if (rootPairs != null && rootPairs.isEmpty()) return emptyArray()

        val maxVisited = (limit.toLong() * 4L)
            .coerceIn(MAX_VISITED_FLOOR.toLong(), MAX_VISITED_CEILING.toLong())
            .toInt()
        var visited = 0
        val out = LinkedHashSet<String>()

        for (raw in paths) {
            if (out.size >= limit || visited >= maxVisited) break
            visited += 1
            val p = (raw as? String)?.trim().orEmpty()
            if (p.isEmpty()) continue
            val path = runCatching { Path.of(p) }.getOrNull() ?: continue
            if (!path.isAbsolute) continue
            val normPath = path.normalize()
            val attrs = runCatching {
                Files.readAttributes(normPath, BasicFileAttributes::class.java, LinkOption.NOFOLLOW_LINKS)
            }.getOrNull() ?: continue
            if (attrs.isSymbolicLink) continue
            val realPath = runCatching { normPath.toRealPath() }.getOrNull() ?: continue

            val canonicalRoot: Path? = if (rootPairs != null) {
                val match = rootPairs.firstOrNull { (rawRoot, realRoot) ->
                    realPath.startsWith(realRoot) &&
                        (!normPath.startsWith(rawRoot) || !hasSymlinkBelow(rawRoot, normPath)) &&
                        (!normPath.startsWith(realRoot) || !hasSymlinkBelow(realRoot, normPath)) &&
                        (normPath.startsWith(rawRoot) || normPath.startsWith(realRoot))
                } ?: continue
                match.second
            } else {
                null
            }

            if (attrs.isRegularFile) {
                out.add(realPath.toString())
            } else if (attrs.isDirectory) {
                runCatching {
                    Files.walkFileTree(
                        realPath,
                        EnumSet.noneOf(FileVisitOption::class.java),
                        MAX_SCAN_DEPTH,
                        object : SimpleFileVisitor<Path>() {
                            override fun preVisitDirectory(
                                dir: Path,
                                dirAttrs: BasicFileAttributes,
                            ): FileVisitResult {
                                visited += 1
                                if (visited > maxVisited || out.size >= limit) {
                                    return FileVisitResult.TERMINATE
                                }
                                if (dirAttrs.isSymbolicLink) {
                                    return FileVisitResult.SKIP_SUBTREE
                                }
                                if (canonicalRoot != null && !dir.startsWith(canonicalRoot)) {
                                    return FileVisitResult.SKIP_SUBTREE
                                }
                                return FileVisitResult.CONTINUE
                            }

                            override fun visitFile(
                                file: Path,
                                fileAttrs: BasicFileAttributes,
                            ): FileVisitResult {
                                visited += 1
                                if (visited > maxVisited || out.size >= limit) {
                                    return FileVisitResult.TERMINATE
                                }
                                if (fileAttrs.isRegularFile && !fileAttrs.isSymbolicLink) {
                                    if (canonicalRoot == null || file.startsWith(canonicalRoot)) {
                                        out.add(file.toString())
                                    }
                                }
                                return if (out.size >= limit) {
                                    FileVisitResult.TERMINATE
                                } else {
                                    FileVisitResult.CONTINUE
                                }
                            }

                            override fun visitFileFailed(
                                file: Path,
                                exc: IOException,
                            ): FileVisitResult {
                                visited += 1
                                return if (visited > maxVisited) {
                                    FileVisitResult.TERMINATE
                                } else {
                                    FileVisitResult.CONTINUE
                                }
                            }
                        },
                    )
                }
            }
        }
        return out.toTypedArray()
    }

    /** Indexes [paths] in `MediaStore` on a background thread. */
    fun scanSaved(context: Context, paths: List<*>?) {
        if (paths.isNullOrEmpty()) return
        val app = context.applicationContext
        val snapshot = paths.toList()
        val roots = canonicalReceiveRoots(app)
        scanner.execute {
            val files = scannablePaths(snapshot, allowedRoots = roots)
            if (files.isNotEmpty()) {
                MediaScannerConnection.scanFile(app, files, null, null)
            }
        }
    }
}

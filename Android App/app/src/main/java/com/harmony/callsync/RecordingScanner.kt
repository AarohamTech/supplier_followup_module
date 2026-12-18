package com.harmony.callsync

import android.content.Context
import android.util.Log

/** Finds new, fully-written recordings in the dialer folders and queues them in [UploadDb]. */
class RecordingScanner(context: Context) {
    private val settings = AppSettings(context)
    private val db = UploadDb.get(context)

    data class Result(val queued: Int, val stillWriting: Int)

    fun scan(): Result {
        val since = settings.syncFromMillis
        val now = System.currentTimeMillis()
        var queued = 0
        var stillWriting = 0

        for (folder in RecordingSources.existingFolders(settings)) {
            folder.walkTopDown().maxDepth(3)
                .filter { it.isFile && RecordingSources.isAudio(it) && it.length() > 0 && it.lastModified() >= since }
                .forEach { file ->
                    // The dialer may still be finalising the file right after the call ends.
                    if (now - file.lastModified() < STABLE_AFTER_MS) {
                        stillWriting++
                        return@forEach
                    }
                    // Storage is case-insensitive, so normalise the key to avoid double uploads
                    // when two known folder spellings resolve to the same directory.
                    val key = file.absolutePath.lowercase()
                    if (db.insertIfNew(key, file.absolutePath, file.name, file.length(), file.lastModified())) {
                        queued++
                        Log.i(TAG, "Queued ${file.absolutePath}")
                    }
                }
        }
        return Result(queued, stillWriting)
    }

    private companion object {
        const val TAG = "RecordingScanner"
        const val STABLE_AFTER_MS = 5_000L
    }
}

package com.harmony.callsync

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

data class RecordingEntry(
    val key: String,
    val path: String,
    val name: String,
    val size: Long,
    val modified: Long,
    val status: String,
    val attempts: Int,
    val lastError: String?,
    val uploadedAt: Long?,
    /** True once the phone's copy was deleted after the server confirmed it stored the file. */
    val deletedLocal: Boolean = false,
    /** The server's id for this upload; H-Connect knows the call as CALL-<serverId>. */
    val serverId: Long? = null,
)

/** Tracks every recording we have seen so each file is uploaded exactly once. */
class UploadDb private constructor(context: Context) :
    SQLiteOpenHelper(context.applicationContext, "uploads.db", null, 3) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE recordings (
                key TEXT PRIMARY KEY,
                path TEXT NOT NULL,
                name TEXT NOT NULL,
                size INTEGER NOT NULL,
                modified INTEGER NOT NULL,
                status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                detected_at INTEGER NOT NULL,
                uploaded_at INTEGER,
                deleted_local INTEGER NOT NULL DEFAULT 0,
                server_id INTEGER
            )
            """.trimIndent()
        )
        db.execSQL("CREATE INDEX idx_status ON recordings(status)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) db.execSQL("ALTER TABLE recordings ADD COLUMN deleted_local INTEGER NOT NULL DEFAULT 0")
        // The server's upload id (receipt "upload_id", server 2026-12-15+): H-Connect's CALL-<id>.
        if (oldVersion < 3) db.execSQL("ALTER TABLE recordings ADD COLUMN server_id INTEGER")
    }

    /** Returns true if the file was new and queued. */
    fun insertIfNew(key: String, path: String, name: String, size: Long, modified: Long): Boolean {
        val values = ContentValues().apply {
            put("key", key); put("path", path); put("name", name)
            put("size", size); put("modified", modified)
            put("status", STATUS_PENDING); put("detected_at", System.currentTimeMillis())
        }
        return writableDatabase.insertWithOnConflict("recordings", null, values, SQLiteDatabase.CONFLICT_IGNORE) != -1L
    }

    fun pendingUploads(maxAttempts: Int): List<RecordingEntry> = query(
        "status IN (?, ?) AND attempts < ?",
        arrayOf(STATUS_PENDING, STATUS_FAILED, maxAttempts.toString()),
        "modified ASC", null
    )

    fun recent(limit: Int): List<RecordingEntry> = query(null, null, "detected_at DESC", limit.toString())

    fun countByStatus(): Map<String, Int> = readableDatabase
        .rawQuery("SELECT status, COUNT(*) FROM recordings GROUP BY status", null)
        .use { c -> buildMap { while (c.moveToNext()) put(c.getString(0), c.getInt(1)) } }

    fun markUploaded(key: String, deletedLocal: Boolean = false, note: String? = null, serverId: Long? = null) = update(key, ContentValues().apply {
        put("status", STATUS_UPLOADED); put("uploaded_at", System.currentTimeMillis())
        if (serverId != null) put("server_id", serverId)
        put("deleted_local", if (deletedLocal) 1 else 0)
        if (note == null) putNull("last_error") else put("last_error", note.take(500))
    })

    fun markFailed(key: String, error: String) {
        writableDatabase.execSQL(
            "UPDATE recordings SET status = ?, attempts = attempts + 1, last_error = ? WHERE key = ?",
            arrayOf(STATUS_FAILED, error.take(500), key)
        )
    }

    /** Network/temporary problem: stay pending and keep retrying without using up an attempt. */
    fun markWaiting(key: String, error: String) = update(key, ContentValues().apply {
        put("status", STATUS_PENDING); put("last_error", error.take(500))
    })

    /** Not to be uploaded (call on a SIM the user excluded). Kept on the phone; never retried. */
    fun markSkipped(key: String, reason: String) = update(key, ContentValues().apply {
        put("status", STATUS_SKIPPED); put("last_error", reason.take(500))
    })

    fun markMissing(key: String) = update(key, ContentValues().apply {
        put("status", STATUS_MISSING); put("last_error", "File no longer exists")
    })

    /** Gives failed uploads a fresh set of attempts. */
    fun resetFailed() {
        writableDatabase.execSQL("UPDATE recordings SET attempts = 0 WHERE status = ?", arrayOf(STATUS_FAILED))
    }

    private fun update(key: String, values: ContentValues) {
        writableDatabase.update("recordings", values, "key = ?", arrayOf(key))
    }

    private fun query(where: String?, args: Array<String>?, order: String, limit: String?): List<RecordingEntry> =
        readableDatabase.query("recordings", null, where, args, null, null, order, limit).use { c ->
            buildList { while (c.moveToNext()) add(c.toEntry()) }
        }

    private fun Cursor.toEntry() = RecordingEntry(
        key = getString(getColumnIndexOrThrow("key")),
        path = getString(getColumnIndexOrThrow("path")),
        name = getString(getColumnIndexOrThrow("name")),
        size = getLong(getColumnIndexOrThrow("size")),
        modified = getLong(getColumnIndexOrThrow("modified")),
        status = getString(getColumnIndexOrThrow("status")),
        attempts = getInt(getColumnIndexOrThrow("attempts")),
        lastError = getColumnIndexOrThrow("last_error").let { if (isNull(it)) null else getString(it) },
        uploadedAt = getColumnIndexOrThrow("uploaded_at").let { if (isNull(it)) null else getLong(it) },
        deletedLocal = getInt(getColumnIndexOrThrow("deleted_local")) == 1,
        serverId = getColumnIndexOrThrow("server_id").let { if (isNull(it)) null else getLong(it) },
    )

    companion object {
        const val STATUS_PENDING = "pending"
        const val STATUS_UPLOADED = "uploaded"
        const val STATUS_FAILED = "failed"
        const val STATUS_MISSING = "missing"
        /** Call on a SIM the user chose not to upload: stays on the phone, never uploaded. */
        const val STATUS_SKIPPED = "skipped"

        @Volatile private var instance: UploadDb? = null
        fun get(context: Context): UploadDb =
            instance ?: synchronized(this) { instance ?: UploadDb(context).also { instance = it } }
    }
}

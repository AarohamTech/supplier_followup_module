package com.harmony.callsync

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.provider.CallLog
import androidx.core.content.ContextCompat
import kotlin.math.abs

/** Optional: matches a recording to its call-log entry to attach number, direction and duration. */
object CallLogLookup {

    data class CallInfo(
        val number: String?,
        val contactName: String?,
        val direction: String,
        val durationSec: Long,
        val startedAt: Long,
        /** Which SIM / calling account the call used (dual-SIM phones). */
        val phoneAccountId: String? = null,
    )

    fun find(context: Context, recordingModified: Long): CallInfo? {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CALL_LOG) != PackageManager.PERMISSION_GRANTED) {
            return null
        }
        val projection = arrayOf(
            CallLog.Calls.NUMBER, CallLog.Calls.CACHED_NAME, CallLog.Calls.TYPE,
            CallLog.Calls.DURATION, CallLog.Calls.DATE, CallLog.Calls.PHONE_ACCOUNT_ID
        )
        // Calls that started up to 6 h before the file was last written.
        val selection = "${CallLog.Calls.DATE} BETWEEN ? AND ?"
        val args = arrayOf((recordingModified - 6 * HOUR).toString(), (recordingModified + MINUTE).toString())

        return try {
            context.contentResolver.query(
                CallLog.Calls.CONTENT_URI, projection, selection, args, "${CallLog.Calls.DATE} DESC"
            )?.use { c ->
                var best: CallInfo? = null
                var bestDistance = Long.MAX_VALUE
                while (c.moveToNext()) {
                    val start = c.getLong(4)
                    val duration = c.getLong(3)
                    val end = start + duration * 1000
                    // The file is written from call start until call end (plus a little finalising time).
                    if (recordingModified !in (start - MINUTE)..(end + 5 * MINUTE)) continue
                    val distance = abs(end - recordingModified)
                    if (distance < bestDistance) {
                        bestDistance = distance
                        best = CallInfo(
                            number = c.getString(0),
                            contactName = c.getString(1),
                            direction = directionOf(c.getInt(2)),
                            durationSec = duration,
                            startedAt = start,
                            phoneAccountId = c.getString(5),
                        )
                    }
                }
                best
            }
        } catch (e: SecurityException) {
            null
        }
    }

    private fun directionOf(type: Int) = when (type) {
        CallLog.Calls.INCOMING_TYPE -> "incoming"
        CallLog.Calls.OUTGOING_TYPE -> "outgoing"
        CallLog.Calls.MISSED_TYPE -> "missed"
        CallLog.Calls.REJECTED_TYPE -> "rejected"
        else -> "other"
    }

    private const val MINUTE = 60_000L
    private const val HOUR = 60 * MINUTE
}

package com.harmony.callsync

import android.content.Context

/**
 * Which SIM's calls are uploaded, on dual-SIM phones (Profile & settings > SIMs to upload).
 *
 * "Both SIMs" (default) uploads everything. Picking one SIM uploads only calls made or received on
 * it; recordings of calls on the other SIM are marked "skipped": never uploaded and never deleted.
 * The choice is stored by subscription id, which stays with the SIM card even if it moves slot.
 *
 * Privacy first: when one SIM is picked and the app can't tell which SIM a call used (no call-log
 * permission, or the recording didn't match a call-log entry), the recording is NOT uploaded,
 * unless the phone has only the picked SIM in it at that moment.
 */
object SimChoice {

    sealed interface Decision {
        data object Upload : Decision
        /** Not uploaded; [reason] is shown in the recordings list. */
        data class Skip(val reason: String) : Decision
    }

    /** The chosen subscription id, or null for "Both SIMs". */
    fun chosen(context: Context): Int? = AppSettings(context).simFilter

    fun decide(context: Context, call: CallLogLookup.CallInfo?): Decision {
        val wanted = chosen(context) ?: return Decision.Upload
        val sims = OwnerNumber.sims(context)
        // No SIM list (Phone permission withdrawn): can't check, so don't risk uploading a personal call.
        if (sims.isEmpty()) return Decision.Skip("Not uploaded: allow Phone permission to tell your SIMs apart")
        val used = OwnerNumber.simForCall(context, call?.phoneAccountId, sims)
        return when {
            used != null && used.subId == wanted -> Decision.Upload
            used != null -> Decision.Skip("Not uploaded: call on ${label(used)}")
            sims.singleOrNull()?.subId == wanted -> Decision.Upload
            else -> Decision.Skip("Not uploaded: couldn't tell which SIM this call used")
        }
    }

    /** "SIM 1 · Jio" */
    fun label(sim: OwnerNumber.Sim) = "SIM ${sim.slot}" + (sim.name?.let { " · $it" } ?: "")
}

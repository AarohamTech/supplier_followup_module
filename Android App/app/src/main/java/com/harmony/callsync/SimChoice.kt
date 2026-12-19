package com.harmony.callsync

import android.content.Context

/**
 * Which SIM's calls are uploaded, on dual-SIM phones (Profile & settings > SIMs to upload).
 *
 * By default every SIM's calls are uploaded. With some SIMs unticked, only calls made or received on
 * a ticked SIM go up; recordings of calls on the others are marked "skipped": never uploaded, never deleted.
 * The choice is stored by subscription id, which stays with the SIM card even if it moves slot.
 *
 * Privacy first: when a SIM is unticked and the app can't tell which SIM a call used (no call-log
 * permission, or the recording didn't match a call-log entry), the recording is NOT uploaded.
 */
object SimChoice {

    sealed interface Decision {
        data object Upload : Decision
        /** Not uploaded; [reason] is shown in the recordings list. */
        data class Skip(val reason: String) : Decision
    }

    /** The chosen subscription ids, or null for every SIM. */
    fun chosen(context: Context): Set<Int>? = AppSettings(context).simFilterIds

    fun decide(context: Context, call: CallLogLookup.CallInfo?): Decision {
        val wanted = chosen(context) ?: return Decision.Upload
        val sims = OwnerNumber.sims(context)
        // No SIM list (Phone permission withdrawn): can't check, so don't risk uploading a personal call.
        if (sims.isEmpty()) return Decision.Skip("Not uploaded: allow Phone permission to tell your SIMs apart")
        val used = OwnerNumber.simForCall(context, call?.phoneAccountId, sims)
        // Every SIM in the phone is ticked: nothing to filter.
        if (sims.all { it.subId in wanted }) return Decision.Upload
        return when {
            used != null && used.subId in wanted -> Decision.Upload
            used != null -> Decision.Skip("Not uploaded: call on ${label(used)}")
            else -> Decision.Skip("Not uploaded: couldn't tell which SIM this call used")
        }
    }

    /** "SIM 1 · Jio" */
    fun label(sim: OwnerNumber.Sim) = "SIM ${sim.slot}" + (sim.name?.let { " · $it" } ?: "")
}

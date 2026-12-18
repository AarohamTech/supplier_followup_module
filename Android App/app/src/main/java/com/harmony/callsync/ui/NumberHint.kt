package com.harmony.callsync.ui

import android.Manifest
import android.app.Activity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import com.google.android.gms.auth.api.identity.GetPhoneNumberHintIntentRequest
import com.google.android.gms.auth.api.identity.Identity
import com.harmony.callsync.AppSettings
import com.harmony.callsync.OwnerNumber

/**
 * Finds the user's own mobile number without typing:
 * 1. asks for the "Phone" permissions and reads the SIM;
 * 2. if the SIM doesn't report it, shows Google's Phone Number Hint, where the user taps their number.
 *
 * Returns a function to start it; [onDone] gets a short message for the user (or null).
 */
@Composable
internal fun rememberNumberFinder(onDone: (String?) -> Unit): (showHint: Boolean) -> Unit {
    val ctx = LocalContext.current
    val settings = remember { AppSettings(ctx) }

    val hintLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { result ->
        if (result.resultCode != Activity.RESULT_OK || result.data == null) { onDone(null); return@rememberLauncherForActivityResult }
        val number = runCatching { Identity.getSignInClient(ctx).getPhoneNumberFromIntent(result.data) }.getOrNull()
            ?.let { OwnerNumber.normalise(it) }
        if (number != null) {
            settings.hintNumber = number
            onDone("Your number is saved")
        } else onDone(null)
    }

    fun showHint() {
        Identity.getSignInClient(ctx)
            .getPhoneNumberHintIntent(GetPhoneNumberHintIntentRequest.builder().build())
            .addOnSuccessListener { pending ->
                runCatching { hintLauncher.launch(IntentSenderRequest.Builder(pending.intentSender).build()) }
                    .onFailure { onDone("This phone can't suggest its number") }
            }
            .addOnFailureListener { onDone("This phone can't suggest its number") }
    }

    val wantHint = remember { booleanArrayOf(false) }   // survives recomposition, shared with the callbacks
    val permLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        when {
            OwnerNumber.simKnows(ctx) -> onDone("Number read from the SIM")
            wantHint[0] -> showHint()
            else -> onDone(null)
        }
    }

    return remember {
        { withHint: Boolean ->
            wantHint[0] = withHint
            val needed = listOf(Manifest.permission.READ_PHONE_STATE, Manifest.permission.READ_PHONE_NUMBERS)
            if (needed.all { com.harmony.callsync.Perms.has(ctx, it) }) {
                if (OwnerNumber.simKnows(ctx)) onDone("Number read from the SIM") else if (withHint) showHint() else onDone(null)
            } else permLauncher.launch(needed.toTypedArray())
        }
    }
}

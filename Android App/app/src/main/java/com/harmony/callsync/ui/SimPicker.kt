package com.harmony.callsync.ui

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.harmony.callsync.AppSettings
import com.harmony.callsync.OwnerNumber
import com.harmony.callsync.Perms
import com.harmony.callsync.SimChoice

/** What the "SIMs to upload" row says: "Both SIMs", "Only SIM 1 · Jio", or a warning. */
internal fun simSummary(sims: List<OwnerNumber.Sim>, settings: AppSettings): String {
    val chosen = settings.simFilter ?: return "Both SIMs · every recorded call is uploaded"
    val sim = sims.firstOrNull { it.subId == chosen }
        ?: return "${settings.simFilterLabel.ifBlank { "The SIM you picked" }} isn't in the phone · nothing is uploaded"
    return "Only ${SimChoice.label(sim)}" + (sim.number?.let { " · " + formatNumber(it) } ?: "")
}

/** True when the chosen SIM was removed: shown in red. */
internal fun simMissing(sims: List<OwnerNumber.Sim>, settings: AppSettings) =
    settings.simFilter?.let { id -> sims.none { it.subId == id } } ?: false

/**
 * The choice itself: "Both SIMs", or one SIM card each, as large radio cards.
 * Saves straight away; [onChanged] is told the new summary.
 */
@Composable
internal fun SimOptions(onChanged: (String) -> Unit) {
    val h = LocalHc.current
    val ctx = LocalContext.current
    val settings = remember { AppSettings(ctx) }
    var reloads by remember { mutableIntStateOf(0) }
    val sims = remember(reloads) { OwnerNumber.sims(ctx) }
    var chosen by remember { mutableStateOf(settings.simFilter) }
    val permLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { reloads++ }
    val hasCallLog = remember(reloads) { Perms.has(ctx, Manifest.permission.READ_CALL_LOG) }

    fun pick(sim: OwnerNumber.Sim?) {
        chosen = sim?.subId
        settings.simFilter = sim?.subId
        settings.simFilterLabel = sim?.let { SimChoice.label(it) }.orEmpty()
        settings.simChoiceAsked = true
        onChanged(sim?.let { "Only calls on ${SimChoice.label(it)} will be uploaded" } ?: "Calls on both SIMs will be uploaded")
    }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (sims.isEmpty()) {
            Text("Allow the Phone permission so the app can see the SIMs in this phone.", color = h.text2,
                style = MaterialTheme.typography.bodyLarge)
            RedButton("Allow", { permLauncher.launch(arrayOf(Manifest.permission.READ_PHONE_STATE, Manifest.permission.READ_PHONE_NUMBERS)) },
                Modifier.fillMaxWidth())
            return@Column
        }
        SimOption("Both SIMs", "Every recorded call is uploaded", chosen == null) { pick(null) }
        sims.forEach { sim ->
            SimOption(
                title = "Only ${SimChoice.label(sim)}",
                subtitle = (sim.number?.let { formatNumber(it) + " · " } ?: "") +
                    sims.filter { it != sim }.joinToString(", ") { "SIM ${it.slot}" }.ifEmpty { "other SIM" }.let { "Calls on $it are not uploaded" },
                selected = chosen == sim.subId,
            ) { pick(sim) }
        }
        // A missing SIM that is still the choice: show it so the user can see why nothing uploads.
        chosen?.takeIf { id -> sims.none { it.subId == id } }?.let {
            SimOption("Only ${settings.simFilterLabel.ifBlank { "the SIM you picked" }}",
                "Not in this phone now: nothing is uploaded until you pick again", selected = true, warn = true) {}
        }
        if (chosen != null && !hasCallLog) {
            Text("Allow Call log so the app can tell which SIM each call used. Until then, calls are not uploaded.",
                color = h.redText, style = MaterialTheme.typography.bodyMedium)
            RedButton("Allow call log", { permLauncher.launch(arrayOf(Manifest.permission.READ_CALL_LOG)) }, Modifier.fillMaxWidth())
        }
        Text("Recordings of calls that aren't uploaded are left on the phone as they are. Changing this later doesn't upload calls that were already left out.",
            color = h.muted, style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable
private fun SimOption(title: String, subtitle: String, selected: Boolean, warn: Boolean = false, onClick: () -> Unit) {
    val h = LocalHc.current
    val accent = if (warn) h.redText else h.red
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
            .background(if (selected) h.redTint else h.card)
            .border(if (selected) 2.dp else 1.dp, if (selected) accent else h.border, RoundedCornerShape(16.dp))
            .clickable(role = Role.RadioButton, onClick = onClick)
            .padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier.size(22.dp).clip(CircleShape).border(2.dp, if (selected) accent else h.faint, CircleShape),
            contentAlignment = Alignment.Center,
        ) { if (selected) Box(Modifier.size(12.dp).clip(CircleShape).background(accent)) }
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(title, color = h.text, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold))
            Text(subtitle, color = if (warn) h.redText else h.muted, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

/** Asked once on a dual-SIM phone: "Which calls should be uploaded?" Also re-asked if the chosen SIM is removed. */
@Composable
internal fun SimChoiceDialog(onDone: (String?) -> Unit) {
    val h = LocalHc.current
    val ctx = LocalContext.current
    val missing = remember { simMissing(OwnerNumber.sims(ctx), AppSettings(ctx)) }
    var message by remember { mutableStateOf<String?>(null) }
    AlertDialog(
        onDismissRequest = { onDone(message) },
        title = { Text(if (missing) "The SIM you picked isn't in the phone" else "This phone has 2 SIMs") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(if (missing) "No calls are uploaded until you choose again."
                    else "Which calls should be uploaded? For example, pick your work SIM to keep personal calls off the server.",
                    color = h.text2, style = MaterialTheme.typography.bodyLarge)
                SimOptions { message = it }
            }
        },
        confirmButton = { TextButton(onClick = { onDone(message) }) { Text("Done", color = h.red) } },
    )
}

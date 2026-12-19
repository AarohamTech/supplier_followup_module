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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.graphics.Color
import com.harmony.callsync.R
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

/** The SIMs whose calls go up right now: the ticked ones that are in the phone (all of them when nothing is set). */
internal fun tickedSims(sims: List<OwnerNumber.Sim>, settings: AppSettings): List<OwnerNumber.Sim> =
    settings.simFilterIds?.let { ids -> sims.filter { it.subId in ids } } ?: sims

/** What the "SIMs to upload" row says: "SIM 1 · Jio and SIM 2 · Airtel", "SIM 1 · Jio only", or a warning. */
internal fun simSummary(sims: List<OwnerNumber.Sim>, settings: AppSettings): String {
    if (sims.isEmpty()) return "Allow Phone permission to see your SIMs"
    val ticked = tickedSims(sims, settings)
    return when {
        ticked.isEmpty() -> "${settings.simFilterLabel.ifBlank { "The SIM you picked" }} isn't in the phone · nothing is uploaded"
        ticked.size == sims.size && sims.size > 1 -> "Both SIMs · " + sims.joinToString(" and ") { SimChoice.label(it) }
        ticked.size == sims.size -> SimChoice.label(sims[0]) + (sims[0].number?.let { " · " + formatNumber(it) } ?: "")
        else -> ticked.joinToString(", ") { SimChoice.label(it) } + " only"
    }
}

/** True when none of the ticked SIMs is in the phone (they were removed): shown in red, nothing uploads. */
internal fun simMissing(sims: List<OwnerNumber.Sim>, settings: AppSettings) =
    sims.isNotEmpty() && tickedSims(sims, settings).isEmpty()

/**
 * The SIMs in this phone, one card each with a tick box: tick the SIMs whose calls are uploaded
 * (one or both). At least one stays ticked. Saves straight away; [onChanged] gets a short message.
 */
@Composable
internal fun SimOptions(onChanged: (String) -> Unit) {
    val h = LocalHc.current
    val ctx = LocalContext.current
    val settings = remember { AppSettings(ctx) }
    var reloads by remember { mutableIntStateOf(0) }
    val sims = remember(reloads) { OwnerNumber.sims(ctx) }
    var ticked by remember(reloads) { mutableStateOf(tickedSims(sims, settings).map { it.subId }.toSet()) }
    val permLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { reloads++ }
    val hasCallLog = remember(reloads) { Perms.has(ctx, Manifest.permission.READ_CALL_LOG) }

    fun toggle(sim: OwnerNumber.Sim) {
        val next = if (sim.subId in ticked) ticked - sim.subId else ticked + sim.subId
        if (next.isEmpty()) {
            onChanged("Keep at least one SIM ticked. To stop all uploads, turn off \"Upload after each call\".")
            return
        }
        ticked = next
        val all = sims.all { it.subId in next }
        settings.simFilterIds = if (all) null else next          // every SIM ticked = no filter
        settings.simFilterLabel = sims.filter { it.subId in next }.joinToString(", ") { SimChoice.label(it) }
        settings.simChoiceAsked = true
        onChanged(if (all) "Calls on ${if (sims.size > 1) "both SIMs" else SimChoice.label(sims[0])} will be uploaded"
            else "Only calls on ${settings.simFilterLabel} will be uploaded")
    }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (sims.isEmpty()) {
            Text("Allow the Phone permission so the app can see the SIMs in this phone.", color = h.text2,
                style = MaterialTheme.typography.bodyLarge)
            RedButton("Allow", { permLauncher.launch(arrayOf(Manifest.permission.READ_PHONE_STATE, Manifest.permission.READ_PHONE_NUMBERS)) },
                Modifier.fillMaxWidth())
            return@Column
        }
        Text(if (sims.size > 1) "Tick the SIMs whose calls should be uploaded. Tick both to upload every call."
            else "This phone has one SIM. Its calls are uploaded. If you add a second SIM, it will be listed here too.",
            color = h.text2, style = MaterialTheme.typography.bodyLarge)
        sims.forEach { sim ->
            val on = sim.subId in ticked
            SimCheck(
                title = SimChoice.label(sim),
                subtitle = (sim.number?.let { formatNumber(it) } ?: "Number not shown by the SIM") +
                    if (on) " · calls uploaded" else " · calls stay on the phone",
                checked = on,
                // The only ticked SIM can't be unticked (and a single-SIM phone has nothing to choose).
                enabled = sims.size > 1,
            ) { toggle(sim) }
        }
        // Ticked SIMs that were taken out of the phone: say why nothing uploads.
        if (simMissing(sims, settings)) {
            Text("${settings.simFilterLabel.ifBlank { "The SIM you picked" }} isn't in this phone, so no calls are uploaded. Tick a SIM above.",
                color = h.redText, style = MaterialTheme.typography.bodyMedium)
        }
        if (ticked.size < sims.size && !hasCallLog) {
            Text("Allow Call log so the app can tell which SIM each call used. Until then, calls are not uploaded.",
                color = h.redText, style = MaterialTheme.typography.bodyMedium)
            RedButton("Allow call log", { permLauncher.launch(arrayOf(Manifest.permission.READ_CALL_LOG)) }, Modifier.fillMaxWidth())
        }
        if (sims.size > 1) {
            Text("Recordings of calls that aren't uploaded are left on the phone as they are. Ticking a SIM later doesn't upload calls that were already left out.",
                color = h.muted, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

@Composable
private fun SimCheck(title: String, subtitle: String, checked: Boolean, enabled: Boolean, onClick: () -> Unit) {
    val h = LocalHc.current
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
            .background(if (checked) h.redTint else h.card)
            .border(if (checked) 2.dp else 1.dp, if (checked) h.red else h.border, RoundedCornerShape(16.dp))
            .clickable(enabled = enabled, role = Role.Checkbox, onClick = onClick)
            .padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier.size(24.dp).clip(RoundedCornerShape(6.dp))
                .background(if (checked) h.red else h.card)
                .border(2.dp, if (checked) h.red else h.faint, RoundedCornerShape(6.dp)),
            contentAlignment = Alignment.Center,
        ) {
            if (checked) Icon(painterResource(R.drawable.hc_check), "Ticked", tint = Color.White, modifier = Modifier.size(16.dp))
        }
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(title, color = h.text, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold))
            Text(subtitle, color = h.muted, style = MaterialTheme.typography.bodyMedium)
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
        title = { Text(if (missing) "The SIM you picked isn't in the phone" else "Which SIMs' calls should be uploaded?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (missing) Text("No calls are uploaded until you tick a SIM.", color = h.text2, style = MaterialTheme.typography.bodyLarge)
                else Text("For example, untick your personal SIM to keep those calls off the server.", color = h.text2,
                    style = MaterialTheme.typography.bodyLarge)
                SimOptions { message = it }
            }
        },
        confirmButton = { TextButton(onClick = { onDone(message) }) { Text("Done", color = h.red) } },
    )
}

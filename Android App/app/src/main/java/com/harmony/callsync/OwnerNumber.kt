package com.harmony.callsync

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.os.Build
import android.telecom.TelecomManager
import android.telephony.SubscriptionInfo
import android.telephony.SubscriptionManager
import android.telephony.TelephonyManager

/**
 * The phone user's own mobile number, without asking them to type it.
 *
 * 1. Read from the SIM cards (needs "Phone numbers" / "Phone" permission). Many Indian SIMs do not
 *    store their number, so this is often blank.
 * 2. Otherwise the number the user tapped in Google's Phone Number Hint ([AppSettings.hintNumber]).
 *
 * On dual-SIM phones the call log says which SIM each call used, so each recording carries the
 * number it was actually made from / received on.
 */
object OwnerNumber {

    /** [name] = the SIM's name as the phone shows it (e.g. "Jio 4G", or what the user renamed it to). */
    data class Sim(val subId: Int, val slot: Int, val number: String?, val name: String? = null)

    /** [source] = "sim" or "hint"; [slot] = 1 or 2 when the SIM used for the call is known. */
    data class Owner(val number: String?, val source: String?, val slot: Int?)

    /** Active SIM cards with their numbers where the SIM reports one. Empty without permission. */
    @SuppressLint("MissingPermission")
    fun sims(context: Context): List<Sim> {
        if (!Perms.hasPhoneState(context)) return emptyList()
        val sm = context.getSystemService(SubscriptionManager::class.java) ?: return emptyList()
        val infos: List<SubscriptionInfo> = try {
            sm.activeSubscriptionInfoList.orEmpty()
        } catch (e: SecurityException) {
            return emptyList()
        }
        return infos.map { info ->
            Sim(info.subscriptionId, info.simSlotIndex + 1, readNumber(context, sm, info)?.let { normalise(it, info.countryIso) },
                (info.displayName?.toString() ?: info.carrierName?.toString())?.trim()?.takeIf { it.isNotEmpty() })
        }.sortedBy { it.slot }
    }

    @Suppress("DEPRECATION")
    @SuppressLint("MissingPermission")
    private fun readNumber(context: Context, sm: SubscriptionManager, info: SubscriptionInfo): String? {
        if (!Perms.has(context, Manifest.permission.READ_PHONE_NUMBERS) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            return null
        }
        return try {
            val n = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) sm.getPhoneNumber(info.subscriptionId) else info.number
            n?.takeIf { it.isNotBlank() } ?: info.number?.takeIf { it.isNotBlank() }
        } catch (e: SecurityException) {
            null
        } catch (e: IllegalArgumentException) {
            null
        }
    }

    /** The number to show in Profile & settings: the first SIM that reports one, else the hint. */
    fun best(context: Context): Owner {
        sims(context).firstOrNull { it.number != null }?.let { return Owner(it.number, "sim", it.slot) }
        return AppSettings(context).hintNumber.takeIf { it.isNotBlank() }?.let { Owner(it, "hint", null) } ?: Owner(null, null, null)
    }

    /** True when the app knows a number from the SIM; the hint is then not needed. */
    fun simKnows(context: Context) = sims(context).any { it.number != null }

    /**
     * The owner's number for one call. [phoneAccountId] is the call log's PHONE_ACCOUNT_ID: which SIM
     * the call used. Falls back to the only SIM, then to the hint number.
     */
    fun forCall(context: Context, phoneAccountId: String?): Owner {
        val sims = sims(context)
        val sim = phoneAccountId?.let { id -> simFor(context, id, sims) } ?: sims.singleOrNull()
        sim?.number?.let { return Owner(it, "sim", sim.slot) }
        val hint = AppSettings(context).hintNumber.takeIf { it.isNotBlank() }
        // On a dual-SIM phone, the hint number may belong to the other SIM: never send that one.
        val otherSims = sims.filter { it != sim }.mapNotNull { it.number }
        return if (hint != null && hint !in otherSims) Owner(hint, "hint", sim?.slot) else Owner(null, null, sim?.slot)
    }

    /** The SIM a call used, from the call log's PHONE_ACCOUNT_ID; null when it can't be told. */
    fun simForCall(context: Context, phoneAccountId: String?, sims: List<Sim> = sims(context)): Sim? =
        phoneAccountId?.let { simFor(context, it, sims) }

    @SuppressLint("MissingPermission")
    private fun simFor(context: Context, accountId: String, sims: List<Sim>): Sim? {
        // Android 11+: ask Telecom which subscription each calling account belongs to.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            try {
                val telecom = context.getSystemService(TelecomManager::class.java)
                val telephony = context.getSystemService(TelephonyManager::class.java)
                telecom?.callCapablePhoneAccounts?.firstOrNull { it.id == accountId }?.let { handle ->
                    val subId = telephony?.getSubscriptionId(handle)
                    sims.firstOrNull { it.subId == subId }?.let { return it }
                }
            } catch (e: SecurityException) {
                // fall through
            }
        }
        // Many phones store the subscription id itself in the call log.
        accountId.toIntOrNull()?.let { id -> sims.firstOrNull { it.subId == id }?.let { return it } }
        return null
    }

    /** "+91 98765 43210", "098765 43210" or "9876543210" -> "+919876543210" (Indian SIMs). */
    fun normalise(raw: String, countryIso: String? = "in"): String? {
        val plus = raw.trim().startsWith("+")
        val digits = raw.filter(Char::isDigit)
        if (digits.length < 8) return null
        val india = countryIso.isNullOrBlank() || countryIso.equals("in", ignoreCase = true)
        return when {
            plus -> "+$digits"
            india && digits.length == 10 -> "+91$digits"
            india && digits.length == 11 && digits.startsWith("0") -> "+91${digits.drop(1)}"
            india && digits.length == 12 && digits.startsWith("91") -> "+$digits"
            else -> digits
        }
    }
}

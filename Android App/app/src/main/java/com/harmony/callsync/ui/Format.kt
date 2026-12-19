package com.harmony.callsync.ui

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToLong

/** ₹ 4,86,200: Indian digit grouping (lakhs, crores), whole rupees. */
fun inr(amount: Double?): String {
    if (amount == null) return "—"
    val n = amount.roundToLong()
    val digits = abs(n).toString()
    val grouped = if (digits.length <= 3) digits else {
        val head = digits.dropLast(3)
        head.reversed().chunked(2).joinToString(",").reversed() + "," + digits.takeLast(3)
    }
    return (if (n < 0) "-₹" else "₹") + grouped
}

/** ₹ 18.4 L / ₹ 1.2 Cr for big summary numbers. */
fun inrShort(amount: Double?): String = when {
    amount == null -> "—"
    abs(amount) >= 1e7 -> "₹" + oneDecimal(amount / 1e7) + " Cr"
    abs(amount) >= 1e5 -> "₹" + oneDecimal(amount / 1e5) + " L"
    else -> inr(amount)
}

private fun oneDecimal(x: Double) = String.format(Locale.US, "%.1f", x).removeSuffix(".0")

/** Quantities: 850, 1,200, 2.5 */
fun qty(x: Double?): String = when {
    x == null -> ""
    x == Math.floor(x) -> inr(x).removePrefix("₹")
    else -> String.format(Locale.US, "%.2f", x).trimEnd('0').trimEnd('.')
}

fun rate(x: Double?): String = if (x == null) "—" else "₹" + String.format(Locale.US, "%.2f", x)

private val DAY_MONTH = DateTimeFormatter.ofPattern("d MMM", Locale.ENGLISH)
private val DAY_MONTH_YEAR = DateTimeFormatter.ofPattern("d MMM yyyy", Locale.ENGLISH)
private val DAY_MONTH_TIME = DateTimeFormatter.ofPattern("d MMM, HH:mm", Locale.ENGLISH)

fun dayMonth(d: LocalDate?): String = d?.format(DAY_MONTH) ?: "—"
fun dayMonthYear(d: LocalDate?): String = d?.format(DAY_MONTH_YEAR) ?: "—"
fun dayMonthTime(t: Instant?): String = t?.atZone(ZoneId.systemDefault())?.format(DAY_MONTH_TIME) ?: "—"
fun dayMonth(t: Instant?): String = t?.atZone(ZoneId.systemDefault())?.format(DAY_MONTH) ?: "—"

/** "2 days", "5 hours", "1 day" since [t]. */
fun waited(t: Instant?, now: Instant = Instant.now()): String {
    if (t == null) return ""
    val d = Duration.between(t, now)
    return when {
        d.toDays() >= 1 -> "${d.toDays()} day${if (d.toDays() == 1L) "" else "s"}"
        d.toHours() >= 1 -> "${d.toHours()} hour${if (d.toHours() == 1L) "" else "s"}"
        else -> "${d.toMinutes().coerceAtLeast(1)} min"
    }
}

/** "2 days ago", "just now". */
fun ago(t: Instant?, now: Instant = Instant.now()): String {
    if (t == null) return ""
    val d = Duration.between(t, now)
    return if (d.toMinutes() < 1) "just now" else waited(t, now) + " ago"
}

/** "+8 days" / "-2 days" */
fun dayShift(days: Int): String = (if (days > 0) "+" else "") + "$days day${if (abs(days) == 1) "" else "s"}"

/** 482 kB, 1.2 MB */
fun fileSize(bytes: Long): String = when {
    bytes >= 1_000_000 -> String.format(Locale.US, "%.1f MB", bytes / 1_000_000.0)
    else -> "${(bytes / 1000.0).roundToLong()} kB"
}

/** 4:12 */
fun clock(sec: Int?): String = if (sec == null) "—" else "%d:%02d".format(sec / 60, sec % 60)

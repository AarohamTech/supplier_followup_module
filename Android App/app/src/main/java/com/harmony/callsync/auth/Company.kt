package com.harmony.callsync.auth

/**
 * The company picked on the sign-in screen, as on H-Connect's own login page.
 * [id] is H-Connect's company code (GET /api/auth/companies), sent as "company" with the sign-in.
 * Employee and supplier accounts are pinned to their own company by H-Connect, whatever is picked.
 */
enum class Company(val id: String, val label: String) {
    ENTERPRISE("101", "Enterprise"),
    HARIOM_TECH("102", "Hariom Tech");

    companion object {
        val DEFAULT = HARIOM_TECH  // H-Connect's own default (102)

        /** Also reads the names stored by app versions before 1.3.0. */
        fun fromId(id: String?): Company? = when (id) {
            "enterprise" -> ENTERPRISE
            "hariom_tech" -> HARIOM_TECH
            else -> entries.firstOrNull { it.id == id }
        }
    }
}

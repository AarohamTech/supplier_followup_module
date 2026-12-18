package com.harmony.callsync

import android.os.Environment
import java.io.File

/** Where built-in dialers save call recordings, relative to internal storage root. */
object RecordingSources {

    val KNOWN_FOLDERS = listOf(
        "Recordings/Call",                  // Samsung One UI 4+, Xiaomi HyperOS, OnePlus/Oppo/Realme (ColorOS 12+)
        "Call",                             // Samsung (older One UI)
        "Sounds/Call",                      // Samsung (some older builds)
        "MIUI/sound_recorder/call_rec",     // Xiaomi / Redmi / POCO (MIUI)
        "Recordings/Call recordings",       // Google Phone dialer (where recordings are exported)
        "Music/Recordings/Call Recordings", // OnePlus / Oppo (ColorOS 11)
        "Record/PhoneRecord",               // Realme / Oppo (older)
        "Record/Call",                      // Vivo / OnePlus (older)
        "Recordings/Record/Call",           // Vivo (Funtouch / OriginOS)
        "PhoneRecord",                      // misc. OEMs
    )

    val AUDIO_EXTENSIONS = setOf("m4a", "mp3", "amr", "aac", "wav", "3gp", "ogg", "opus", "awb", "mp4", "3ga")

    val root: File get() = Environment.getExternalStorageDirectory()

    fun allRelativeFolders(settings: AppSettings): List<String> =
        (KNOWN_FOLDERS + settings.customFolders).distinctBy { it.lowercase() }

    fun existingFolders(settings: AppSettings): List<File> =
        allRelativeFolders(settings).map { File(root, it) }.filter { it.isDirectory }

    fun isAudio(file: File) = file.extension.lowercase() in AUDIO_EXTENSIONS
}

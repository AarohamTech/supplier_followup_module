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
        "CubeCallRecorder/All",             // Cube ACR app
        "Music/CubeCallRecorder/All",       // Cube ACR app (older)
        "ACRCalls",                         // ACR Phone / NLL ACR
        "Recordings/Calls",                 // misc. OEMs
        "CallRecordings",                   // misc. call-recorder apps
    )

    val AUDIO_EXTENSIONS = setOf("m4a", "mp3", "amr", "aac", "wav", "3gp", "ogg", "opus", "awb", "mp4", "3ga")

    val root: File get() = Environment.getExternalStorageDirectory()

    fun allRelativeFolders(settings: AppSettings): List<String> =
        (KNOWN_FOLDERS + settings.customFolders).distinctBy { it.lowercase() }

    fun existingFolders(settings: AppSettings): List<File> =
        allRelativeFolders(settings).map { File(root, it) }.filter { it.isDirectory }

    fun isAudio(file: File) = file.extension.lowercase() in AUDIO_EXTENSIONS

    /**
     * What the user typed or picked -> a folder relative to internal storage, with the real
     * spelling of existing folders. Accepts "Recordings/Call", "/storage/emulated/0/Recordings/Call",
     * "/sdcard/...", "Internal storage/...". Null when nothing usable is left.
     */
    fun normaliseFolder(input: String): String? {
        var p = input.trim().replace('\\', '/')
        val prefixes = listOf(root.absolutePath, "/storage/emulated/0", "/storage/self/primary", "/sdcard", "/mnt/sdcard",
            "Internal storage", "Internal shared storage", "Phone storage", "Phone")
        prefixes.firstOrNull { p.startsWith(it, ignoreCase = true) && (p.length == it.length || p[it.length] == '/') }
            ?.let { p = p.substring(it.length) }
        val parts = p.split('/').map { it.trim() }.filter { it.isNotEmpty() && it != "." }
        if (parts.isEmpty() || parts.any { it == ".." }) return null
        // Use the folder's real spelling where it exists (storage ignores case, our duplicate check doesn't).
        var dir = root
        val fixed = parts.map { part ->
            val real = dir.listFiles()?.firstOrNull { it.isDirectory && it.name.equals(part, ignoreCase = true) }?.name ?: part
            dir = File(dir, real); real
        }
        return fixed.joinToString("/")
    }

    /**
     * How deep inside a recording folder to look: dialers that file recordings by date
     * (Call/2026/12/18/x.m4a) or by contact (Call/<name>/<date>/x.m4a) need 4+ levels.
     */
    const val SCAN_DEPTH = 6

    /**
     * Every audio file under [dir], at any name, in sub-folders up to [SCAN_DEPTH] levels.
     * Hidden files and folders are skipped: ".trashed-..." (Android's recycle bin), ".Trash",
     * ".thumbnails", ".nomedia" folders, so deleted recordings are never uploaded.
     */
    fun audioFilesIn(dir: File): Sequence<File> = dir.walkTopDown().maxDepth(SCAN_DEPTH)
        .onEnter { it == dir || !it.name.startsWith(".") }
        .filter { it.isFile && !it.name.startsWith(".") && isAudio(it) && it.length() > 0 }

    /** Recordings currently in one folder (same depth and rules as the scanner). */
    fun recordingsIn(folder: String): List<File> =
        File(root, folder).takeIf { it.isDirectory }?.let { audioFilesIn(it).toList() }.orEmpty()

    /**
     * True when [path] is only inside folders the user added (not a known dialer folder). Such
     * folders may also hold voice notes, music or videos, so only files that match a call in the
     * call log are uploaded from them.
     */
    fun onlyInCustomFolder(path: String, settings: AppSettings): Boolean {
        fun under(folder: String) = path.startsWith(File(root, folder).absolutePath + "/", ignoreCase = true)
        return KNOWN_FOLDERS.none(::under) && settings.customFolders.any(::under)
    }
}

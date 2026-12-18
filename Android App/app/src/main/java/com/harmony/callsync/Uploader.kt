package com.harmony.callsync

import android.annotation.SuppressLint
import android.content.Context
import android.os.Build
import android.provider.Settings
import android.webkit.MimeTypeMap
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import com.harmony.callsync.update.Updater
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.time.Instant
import java.util.concurrent.TimeUnit

/**
 * Sends one recording to the configured server as multipart/form-data.
 *
 * Contract (see server/README.md): POST <upload address>, "Authorization: Bearer <H-Connect token>",
 * parts "file" + "metadata". A 2xx is a success; the phone copy is deleted only when the JSON
 * receipt repeats the size and both SHA-256 values. 408/429/502-504 (and network errors) are
 * temporary: the file is kept and retried later without using up an attempt. 401/403 means the
 * H-Connect sign-in is no longer accepted: the user must sign in again (nothing is lost).
 */
class Uploader(private val context: Context) {

    sealed interface Outcome {
        /** [verified] = the server's receipt (size + SHA-256) matches the local file exactly. */
        data class Success(val verified: Boolean, val serverId: Long? = null) : Outcome
        /** [temporary] = network trouble or server overload: retry without counting an attempt.
         *  [signInNeeded] = the server rejected the H-Connect token (also temporary). */
        data class Failure(val message: String, val temporary: Boolean = false, val signInNeeded: Boolean = false) : Outcome
    }

    private val settings = AppSettings(context)

    fun upload(entry: RecordingEntry, call: CallLogLookup.CallInfo?, token: String): Outcome {
        // The built-in address first; an address saved by an older version only if that can't be reached.
        var last: Outcome = Outcome.Failure("No upload address")
        for (url in settings.uploadUrls) {
            last = uploadTo(url, entry, call, token)
            if (!(last is Outcome.Failure && last.temporary && !last.signInNeeded)) return last
        }
        return last
    }

    private fun uploadTo(url: String, entry: RecordingEntry, call: CallLogLookup.CallInfo?, token: String): Outcome {
        val file = File(entry.path)
        val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(file.extension.lowercase())
            ?: "application/octet-stream"
        // Fingerprint of exactly what we send: the server verifies it, and echoes it back as a receipt.
        val localSize = file.length()
        val localSha256 = try {
            sha256(file)
        } catch (e: IOException) {
            return Outcome.Failure("Could not read the recording: ${e.message}")
        }

        // Two files in one request: the recording, and its metadata as a separate JSON file.
        val metadataBytes = buildMetadata(entry, file, localSize, localSha256, call).toString(2)
            .replace("\\/", "/") // org.json escapes "/" needlessly; keep paths readable in the file
            .toByteArray(Charsets.UTF_8)
        val metadataSha256 = sha256(metadataBytes)

        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("file", file.name, file.asRequestBody(mime.toMediaTypeOrNull()))
            .addFormDataPart(
                "metadata", "${file.nameWithoutExtension}.json",
                metadataBytes.toRequestBody("application/json; charset=utf-8".toMediaType()),
            )
            .build()

        val request = Request.Builder().url(url).post(body).header("Authorization", "Bearer $token").build()
        return try {
            client.newCall(request).execute().use { resp ->
                val text = resp.body?.string().orEmpty()
                if (resp.code == 401 || resp.code == 403) {
                    return@use Outcome.Failure(
                        "Sign-in not accepted by the server (HTTP ${resp.code}); sign in again",
                        temporary = true, signInNeeded = true,
                    )
                }
                if (!resp.isSuccessful) {
                    return@use Outcome.Failure(
                        "HTTP ${resp.code}: ${text.take(200)}",
                        temporary = resp.code == 408 || resp.code == 429 || resp.code in 502..504,
                    )
                }
                val verified = receiptMatches(text, localSize, localSha256, metadataSha256)
                if (!verified && settings.deleteAfterUpload) {
                    // A bare 200 (e.g. from a Wi-Fi login page or proxy) is not proof the file was stored.
                    Outcome.Failure("Server replied HTTP ${resp.code} but did not confirm the file, so it was kept on the phone")
                } else {
                    val serverId = runCatching { JSONObject(text).optLong("upload_id", -1L) }.getOrNull()?.takeIf { it > 0 }
                    Outcome.Success(verified, serverId)
                }
            }
        } catch (e: IOException) {
            Outcome.Failure("Waiting for network/server (${e.javaClass.simpleName})", temporary = true)
        } catch (e: Exception) {
            Outcome.Failure(e.javaClass.simpleName + ": " + (e.message ?: "upload failed"))
        }
    }

    @get:SuppressLint("HardwareIds")
    private val deviceId: String
        get() = Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID) ?: "unknown"

    /**
     * Contents of the metadata file sent alongside each recording. Keys are stable: servers
     * (ours, and H-Connect later) rely on them. Call details appear only when the call log matched.
     */
    private fun buildMetadata(
        entry: RecordingEntry,
        file: File,
        size: Long,
        sha256: String,
        call: CallLogLookup.CallInfo?,
    ): JSONObject = JSONObject().apply {
        put("client_ref", sha1("$deviceId:${entry.key}:${entry.size}"))
        put("file_name", file.name)
        put("file_size", size)
        put("sha256", sha256)
        put("recorded_at", Instant.ofEpochMilli(file.lastModified()).toString())
        put("source_path", file.absolutePath)
        put("device_id", deviceId)
        put("device_model", "${Build.MANUFACTURER} ${Build.MODEL}")
        put("app_version", Updater.currentVersionName(context))
        // H-Connect company the user signed in to (101 / 102); H-Connect keeps the two companies apart.
        com.harmony.callsync.auth.SessionStore(context).get()?.company?.let { put("hconnect_company", it.id) }
        // The user's own number: from the SIM the call used, else from the Phone Number Hint.
        val owner = OwnerNumber.forCall(context, call?.phoneAccountId)
        owner.number?.let { put("owner_number", it); put("owner_number_source", owner.source) }
        owner.slot?.let { put("sim_slot", it) }
        if (call != null) {
            call.number?.let { put("phone_number", it) }
            call.contactName?.let { put("contact_name", it) }
            put("call_direction", call.direction)
            put("call_duration_sec", call.durationSec)
            put("call_started_at", Instant.ofEpochMilli(call.startedAt).toString())
        }
    }

    /**
     * The server's JSON receipt must say ok/duplicate and repeat the exact size and SHA-256 of the
     * recording, and the SHA-256 of the metadata file, i.e. both files arrived intact.
     */
    private fun receiptMatches(body: String, size: Long, sha256: String, metadataSha256: String): Boolean {
        val json = runCatching { JSONObject(body) }.getOrNull() ?: return false
        val status = json.optString("status")
        return (status == "ok" || status == "duplicate") &&
            json.optLong("size", -1L) == size &&
            json.optString("sha256").equals(sha256, ignoreCase = true) &&
            json.optString("metadata_sha256").equals(metadataSha256, ignoreCase = true)
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val n = input.read(buffer)
                if (n < 0) break
                digest.update(buffer, 0, n)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun sha1(s: String) = MessageDigest.getInstance("SHA-1").digest(s.toByteArray())
        .joinToString("") { "%02x".format(it) }

    private companion object {
        val client: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(30, TimeUnit.SECONDS)
            .writeTimeout(10, TimeUnit.MINUTES)
            .readTimeout(2, TimeUnit.MINUTES)
            .build()
    }
}

package com.harmony.callsync.auth

import android.content.Context
import com.harmony.callsync.AppSettings
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * The user's own calls from our upload server (GET /me/calls, /me/calls/{upload id}): transcript
 * with speakers, summary and AI tasks. Used while H-Connect's /api/me/calls is not available.
 * Same JSON shape as H-Connect's, with "source": "callsync"; ids are our upload ids.
 */
object ServerCalls {
    private val client = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(40, TimeUnit.SECONDS)
        .build()

    private fun base(context: Context) = AppSettings(context).serverUrl.trim().trimEnd('/').removeSuffix("/upload")

    suspend fun list(context: Context, s: Session) = get(context, s, "/me/calls?limit=200") { body ->
        val a = JSONArray(body)
        (0 until a.length()).mapNotNull { a.optJSONObject(it)?.let(HConnectApi::parseCall) }
    }

    suspend fun detail(context: Context, s: Session, uploadId: Long) =
        get(context, s, "/me/calls/$uploadId") { body -> HConnectApi.parseCall(JSONObject(body))!! }

    /** Delete one of the user's own calls on our server: recording, metadata, transcript, analysis.
     *  Already gone (404) counts as done. */
    suspend fun delete(context: Context, s: Session, uploadId: Long): HConnectApi.Result<Unit> =
        withContext(Dispatchers.IO) {
            try {
                val req = Request.Builder().url(base(context) + "/me/calls/$uploadId")
                    .header("Authorization", "Bearer ${s.accessToken}").delete().build()
                client.newCall(req).execute().use { resp ->
                    when {
                        resp.isSuccessful || resp.code == 404 -> HConnectApi.Result.Ok(Unit)
                        resp.code == 401 -> HConnectApi.Result.SignInNeeded
                        resp.code == 405 -> HConnectApi.Result.NotAvailable   // server not updated yet
                        else -> HConnectApi.Result.Failure("The server couldn't delete the recording (HTTP ${resp.code})")
                    }
                }
            } catch (e: IOException) {
                HConnectApi.Result.Failure("Can't reach the server. Check the internet connection.")
            }
        }

    private suspend fun <T> get(context: Context, s: Session, path: String, parse: (String) -> T): HConnectApi.Result<T> =
        withContext(Dispatchers.IO) {
            try {
                val req = Request.Builder().url(base(context) + path).header("Authorization", "Bearer ${s.accessToken}").build()
                client.newCall(req).execute().use { resp ->
                    val body = resp.body?.string().orEmpty()
                    when {
                        resp.isSuccessful -> HConnectApi.Result.Ok(parse(body))
                        resp.code == 401 -> HConnectApi.Result.SignInNeeded
                        resp.code == 404 -> HConnectApi.Result.Refused("This call isn't on the server")
                        else -> HConnectApi.Result.Failure("The server couldn't load calls (HTTP ${resp.code})")
                    }
                }
            } catch (e: IOException) {
                HConnectApi.Result.Failure("Can't reach the server. Check the internet connection.")
            } catch (e: Exception) {
                HConnectApi.Result.Failure("Couldn't read the server's answer")
            }
        }
}

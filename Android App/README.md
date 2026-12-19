# Call Recording Sync (Android)

Uploads call recordings made by the phone's **built-in dialer** to your own server as soon as each call ends. Originals are left in place.

## How it works

1. `CallMonitorService` (foreground service) listens for call-state changes.
2. When a call goes from OFFHOOK back to IDLE, `SyncScheduler` queues a `SyncWorker` 8 s later, with a second sweep at 90 s for slow dialers.
3. `RecordingScanner` walks the known recording folders and queues new, fully written audio files in a local SQLite DB (`UploadDb`). Each file is uploaded only once.
4. `Uploader` POSTs each file as `multipart/form-data`. WorkManager retries with backoff when offline or when the server fails.
5. A periodic sync every 15 minutes and a `BootReceiver` catch anything missed.

## Prerequisites

| Item | Notes |
|---|---|
| Android Studio + SDK 36, JDK 17+ | Build with `gradlew assembleDebug` |
| Phone on Android 8+ whose **built-in dialer records calls** | Turn on auto-record in the dialer settings. Since Android 10, third-party apps cannot record calls themselves. |
| A server endpoint | See the contract below. A test receiver is in `server/`. |
| Sideload install | Uses *All files access*, which the Play Store restricts |

## Supported folders (relative to internal storage)

`Recordings/Call` (Samsung, newer Xiaomi/OnePlus/Oppo/Realme), `Call`, `Sounds/Call` (older Samsung), `MIUI/sound_recorder/call_rec` (Xiaomi MIUI), `Recordings/Call recordings` (Google Phone), `Music/Recordings/Call Recordings`, `Record/PhoneRecord`, `Record/Call`, `Recordings/Record/Call`, `PhoneRecord`. You can add more from the app.

> **Google Phone dialer:** on most builds it keeps recordings in app-private storage that no other app can read. Only exported recordings, or builds that write to shared storage, will sync.

## Server contract

`POST <Upload URL>` · `Content-Type: multipart/form-data` · optional `Authorization: Bearer <token>`

Each upload is **one request carrying two files**:

| Part | File | Content type |
|---|---|---|
| `file` | The recording, e.g. `Call X_261208.m4a` | `audio/mp4` (by extension) |
| `metadata` | Its metadata, e.g. `Call X_261208.json` | `application/json` |

The metadata JSON file contains:

| Key | Description |
|---|---|
| `client_ref` | Stable SHA-1 per device+file. Use it to drop duplicates from retries |
| `sha256` | SHA-256 of the recording as the phone has it. The server rejects the upload (`422`) if the received file differs |
| `file_name`, `file_size`, `recorded_at` (ISO-8601), `source_path` | File details |
| `device_id`, `device_model`, `app_version` | Which phone and app version sent it |
| `phone_number`, `contact_name`, `call_direction`, `call_duration_sec`, `call_started_at` | Only if Call-log permission is granted and a matching call is found |

The server stores both side by side (`Call X_261208.m4a` + `Call X_261208.json`), keeping the metadata file byte-for-byte as uploaded. App versions before 1.2 send these values as plain form fields instead; the server still accepts that and generates the `.json` file itself.

**Receipt and delete-after-upload.** On success the server replies `200` with `{"status": "ok" | "duplicate", "stored_as", "size", "sha256", "metadata_stored_as", "metadata_sha256"}`, describing both stored files. With **Delete from phone after upload** on (the default), the app deletes the recording only if the size and SHA-256 of the recording, and the SHA-256 of the metadata file, all match what it sent. A `200` without a matching receipt counts as a failure: the file stays on the phone and is retried. With the switch off, any `2xx` counts as success and nothing is deleted.

Any other response is retried, up to 10 attempts per file; after that, use **Retry failed** in the app. Network errors and `408`/`429`/`502`–`504` retry without using up attempts. `GET <Upload URL>` is used by **Test connection**.

## Running the server

[server/callsync_server.py](server/callsync_server.py) is a single file that uses only the Python 3.8+ standard library, so there is nothing to install. Copy it to the server and run:

```bash
python3 callsync_server.py                     # port 8090, data in ./callsync_data next to the script
python3 callsync_server.py --port 9000 --data-dir /srv/callsync
python3 callsync_server.py --cert fullchain.pem --key privkey.pem              # HTTPS directly
python3 callsync_server.py --public-url https://rec.example.com/upload         # behind nginx/Caddy
python3 callsync_server.py --new-token          # rotate the token (update every phone)
```

At startup it prints the **Upload URL** and **Auth token** to type into the app. The token is created on first run and saved in `callsync_data/server_config.json`, so it stays the same across restarts.

Recordings are saved as `callsync_data/<model>_<device-id>/<YYYY-MM-DD>/<file>`, each with a `.json` file holding the call details. Every upload is also indexed in `callsync_data/index.db` (SQLite). Uploads are streamed to disk, so large files are fine. Retries are de-duplicated by `client_ref`.

Open the port in the server's firewall. To keep the server running after you log out, use a systemd service on Linux, or Task Scheduler / NSSM on Windows.

## Releasing app updates over Wi-Fi

1. Bump `versionCode` (and `versionName`) in [app/build.gradle.kts](app/build.gradle.kts).
2. Run `.\release.ps1 -Notes "What changed"`. This builds the signed APK and publishes it to `server/callsync_data/releases/`. For a remote server, copy `app-release.apk` there and run `python3 callsync_server.py --publish app-release.apk --notes "..."`.
3. Phones show an **Update available** card the next time the app opens, and a notification within about 6 hours. Tapping **Update now** downloads the APK, checks its SHA-256 fingerprint, and Android asks the user to confirm.

**New phones:** open the install link the server prints (`/app/download?token=...`) in the phone's browser.

**Signing key:** updates must be signed with the same key as the installed app. Back up `keystore/` and `keystore.properties` somewhere safe. If they are lost, every phone has to uninstall the app before it can update.

## Quick test (LAN)

```powershell
python server\callsync_server.py     # on your PC, same Wi-Fi as the phone
.\gradlew.bat installDebug           # phone connected with USB debugging
```

Copy the printed Upload URL and token into the app, tap **Test connection** (it should say *token accepted*), then make a call. The recording appears under `server/callsync_data/` about 10 s after you hang up.

## Production notes

- Use **HTTPS**. Cleartext is enabled only for LAN testing (`usesCleartextTraffic` in the manifest).
- On Xiaomi, Oppo, Vivo and Realme, also turn on **Autostart** and set battery to **No restrictions**, or the OS may kill the service.

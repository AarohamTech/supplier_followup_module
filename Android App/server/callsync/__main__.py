"""Command line.

    python -m callsync serve                          # port 8090, 4 workers, data in ../callsync_data
    python -m callsync serve --port 9000 --workers 8
    python -m callsync serve --public-url https://callsync.example.com/upload   # behind Cloudflare etc.
    python -m callsync serve --cert fullchain.pem --key privkey.pem             # serve HTTPS directly
    python -m callsync publish app-release.apk --notes "What changed"           # phones update themselves
    python -m callsync token [--new]                  # show (or rotate) the auth token
"""
import argparse
import os
import socket
import sys

from . import __version__
from .config import DEFAULT_DATA_DIR, load_token

UPLOAD_PATH = "/upload"


def local_addresses():
    ips = []
    try:  # the interface that routes to the internet (no packet is sent)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ips.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        ips += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    seen, result = set(), []
    for ip in ips:
        if ip not in seen and not ip.startswith(("127.", "169.254.")):
            seen.add(ip)
            result.append(ip)
    return result or ["127.0.0.1"]


def cmd_serve(args):
    import uvicorn  # imported here so `publish` and `token` work without the server deps

    data_dir = os.path.abspath(args.data_dir)
    os.makedirs(data_dir, exist_ok=True)
    token = load_token(data_dir, args.token or "", args.new_token)

    # Workers are separate processes: hand them the settings through the environment.
    # The upload limit is per worker: the kernel does not spread connections evenly between
    # workers, so an even split of a total would turn some phones away while others sit idle.
    per_worker = max(1, args.max_uploads_per_worker)
    os.environ.update({
        "CALLSYNC_DATA_DIR": data_dir,
        "CALLSYNC_TOKEN": token,
        "CALLSYNC_MAX_MB": str(args.max_mb),
        "CALLSYNC_MAX_UPLOADS_PER_WORKER": str(per_worker),
        "CALLSYNC_MIN_FREE_MB": str(args.min_free_mb),
        "CALLSYNC_IDLE_TIMEOUT": str(args.idle_timeout),
        "CALLSYNC_DOCS": "1" if args.docs else "",
    })

    # Create / migrate the index once, before the workers start.
    from .storage import Store
    store = Store(data_dir)
    store.init()
    from .releases import latest_release
    rel = latest_release(data_dir)

    scheme = "https" if args.cert else "http"
    if args.public_url:
        urls = [args.public_url]
    elif args.host not in ("0.0.0.0", "::", ""):
        urls = [f"{scheme}://{args.host}:{args.port}{UPLOAD_PATH}"]
    else:
        urls = [f"{scheme}://{ip}:{args.port}{UPLOAD_PATH}" for ip in local_addresses()]

    line = "=" * 66
    print(line)
    print(f" Call Recording Sync server {__version__} (FastAPI)")
    print(f" Listening on   : {args.host}:{args.port} ({scheme.upper()}), {args.workers} workers")
    print(f" Recordings in  : {data_dir}")
    print(f" Received so far: {store.count()}")
    print(f" Capacity       : {per_worker} uploads at once per worker, up to {args.max_mb} MB each")
    if scheme == "http" and not args.public_url:
        print(" Note: plain HTTP. Use HTTPS (Cloudflare Tunnel, --cert/--key or a proxy) outside your LAN.")
    print("-" * 66)
    if rel:
        base = urls[0][: -len(UPLOAD_PATH)] if urls[0].endswith(UPLOAD_PATH) else urls[0].rstrip("/")
        print(f" App release    : {rel['versionName']} ({rel['versionCode']})")
        print(" Install on a new phone (open in its browser):")
        print(f"   {base}/app/download?token={token}")
    else:
        print(" App release    : none published (python -m callsync publish <apk>)")
    print("-" * 66)
    print(" Enter these in the app (Server card):")
    print()
    print(f"   Upload URL : {urls[0]}")
    for other in urls[1:]:
        print(f"                (or {other})")
    print(f"   Auth token : {token}")
    print(line, flush=True)

    uvicorn.run(
        "callsync.main:app",
        host=args.host,
        port=args.port,
        workers=args.workers,
        ssl_certfile=args.cert,
        ssl_keyfile=args.key,
        # cloudflared / a reverse proxy on this machine: trust its X-Forwarded-* headers only.
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
        # Outer guard per worker; uploads beyond --max-uploads already get a friendlier 503.
        limit_concurrency=per_worker * 2 + 50,
        backlog=2048,
        timeout_keep_alive=30,
        timeout_graceful_shutdown=60,  # on restart, let uploads in progress finish
        access_log=False,
        log_level="warning",
    )


def cmd_publish(args):
    from .releases import publish_release
    data_dir = os.path.abspath(args.data_dir)
    os.makedirs(data_dir, exist_ok=True)
    rel = publish_release(data_dir, args.apk, args.version_code, args.version_name, args.notes, replace=args.replace)
    print(f"Published version {rel['versionName']} ({rel['versionCode']}), {rel['size'] // 1024} KB")
    print("Phones will offer the update next time the app opens or within a few hours.")


def cmd_token(args):
    data_dir = os.path.abspath(args.data_dir)
    os.makedirs(data_dir, exist_ok=True)
    token = load_token(data_dir, rotate=args.new)
    if args.new:
        print("New token generated. Restart the server, then enter it on every phone:")
    print(token)


def main():
    for stream in (sys.stdout, sys.stderr):  # contact names may not be ASCII; never crash on print
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    p = argparse.ArgumentParser(prog="python -m callsync", description="Call Recording Sync upload server")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", default=DEFAULT_DATA_DIR, help="where recordings are stored")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("serve", help="run the server", parents=[common])
    s.add_argument("--host", default="0.0.0.0", help="interface to listen on (default: all)")
    s.add_argument("--port", type=int, default=8090)
    s.add_argument("--workers", type=int, default=4, help="worker processes (default: 4)")
    s.add_argument("--max-uploads-per-worker", type=int, default=200,
                   help="uploads in progress at once in each worker; beyond this phones get 503 and retry (default: 200)")
    s.add_argument("--max-mb", type=int, default=500, help="largest accepted upload in MB (default: 500)")
    s.add_argument("--min-free-mb", type=int, default=2048, help="refuse uploads below this much free disk (default: 2048)")
    s.add_argument("--idle-timeout", type=int, default=120, help="drop an upload after this many silent seconds")
    s.add_argument("--token", help="use this auth token instead of the saved one")
    s.add_argument("--new-token", action="store_true", help="generate a fresh token (phones must be updated)")
    s.add_argument("--cert", help="TLS certificate (PEM) to serve HTTPS")
    s.add_argument("--key", help="TLS private key (PEM)")
    s.add_argument("--public-url", help="Upload URL phones use, when behind a domain or tunnel")
    s.add_argument("--docs", action="store_true", help="serve interactive API docs at /docs")
    s.set_defaults(func=cmd_serve)

    pub = sub.add_parser("publish", help="publish an APK as the latest app version", parents=[common])
    pub.add_argument("apk")
    pub.add_argument("--version-code", type=int, help="read from output-metadata.json if omitted")
    pub.add_argument("--version-name", help="read from output-metadata.json if omitted")
    pub.add_argument("--notes", default="", help="release notes shown in the app")
    pub.add_argument("--replace", action="store_true",
                     help="republish the same versionCode (repair a damaged release file)")
    pub.set_defaults(func=cmd_publish)

    t = sub.add_parser("token", help="show the auth token", parents=[common])
    t.add_argument("--new", action="store_true", help="generate a new one (restart the server after)")
    t.set_defaults(func=cmd_token)

    args = p.parse_args()
    if bool(getattr(args, "cert", None)) != bool(getattr(args, "key", None)):
        p.error("--cert and --key must be given together")
    args.func(args)


if __name__ == "__main__":
    main()

#!/usr/bin/env bash
# Test server with a COPY of the data – never test against the real data.
#
#   tools/testserver.sh <port> <work-dir> [--auth [--user <account>]] [--web <dir>] [--family] [--samples]
#
# Copies data/ to <work-dir>/data (only the first time), switches off auto-apply and folder watching
# there, and starts Tuttiphon without schedules on 127.0.0.1:<port>. The server writes its playlists into
# <work-dir>/sandbox (the first time a copy of the real playlist folder, so the states match) and only reads Navidrome:
# no scan, no sync, every call that would change something there is refused. No notifications go out (TUTTIPHON_SANDBOX).
#   --auth        turn on sign-in (a random administrator password in the copy, as if set in the browser) and print
#                 session cookies:
#                 admin = local administrator, user = a user account (--user <account>, otherwise TUTTIPHON_TEST_USER
#                 from dev.local.env, otherwise the first user account of the copied configuration)
#   --web <dir>   own build folder (otherwise web/ in the project) – e.g. after `npx vite build --outDir <dir>`
#   --family      the copy gets a family (only in its configuration – no account in Navidrome, nothing is written
#                 there) if it has none yet (e2e)
#   --samples     with --auth: the copy gets two playlists of the user account with the first music world, one in use
#                 ("e2e-list") and one in the trash ("e2e-trash") – the browser tests need them
# TUTTIPHON_TEST_DATA (dev.local.env or the environment): copy this data folder instead of data/ – say, a backup of
# another instance unpacked somewhere else
# Output with --auth: the lines "admin-cookie: tuttiphon=…" and "user-cookie:  tuttiphon=…" (tests/e2e/setup.js reads them).
# Stop: PID from `ss -ltnp | grep :<port>` – never pkill -f.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
port="${1:?port missing}"; work="${2:?work dir missing}"; shift 2
# Personal settings (not in Git): TUTTIPHON_BASE (Navidrome folder), TUTTIPHON_TEST_USER (account for --auth),
# TUTTIPHON_TEST_DATA (data folder to copy)
if [ -f dev.local.env ]; then set -a; . ./dev.local.env; set +a; fi
auth=0; family=0; samples=0; web="$PWD/web"; user="${TUTTIPHON_TEST_USER:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    --auth) auth=1 ;;
    --family) family=1 ;;
    --samples) samples=1 ;;
    --web) web="$(readlink -f "$2")"; shift ;;
    --user) user="$2"; shift ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
  shift
done
# another server on the port would answer in place of this one – with its own build and data
if [ -n "$(ss -Hltn "sport = :$port")" ]; then
  echo "Port $port is in use – stop the server there first (PID: ss -ltnp | grep :$port)." >&2; exit 1
fi
mkdir -p "$work"
data="$(readlink -f "$work")/data"
# Data source: TUTTIPHON_TEST_DATA or data/ here – in a Git worktree without data/, the one of the main checkout
src="${TUTTIPHON_TEST_DATA:-data}"
if [ -z "${TUTTIPHON_TEST_DATA:-}" ] && [ ! -d "$src" ] && common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"; then
  src="$(dirname "$common")/data"
fi
[ -d "$src" ] || { echo "No data found ($src)." >&2; exit 1; }
if [ ! -d "$data" ]; then
  cp -a "$src" "$data"
  python3 - "$data/config.json" <<'PY'
import json, sys
p = sys.argv[1]; c = json.load(open(p)); s = c["settings"]
s["autoApply"] = False
w = s.get("watch") if isinstance(s.get("watch"), dict) else {}
w["enabled"] = False; s["watch"] = w
json.dump(c, open(p, "w"), ensure_ascii=False, indent=1)
PY
fi
sandbox="$(readlink -f "$work")/sandbox"
if [ ! -d "$sandbox" ]; then
  mkdir -p "$sandbox"
  env -u TUTTIPHON_SANDBOX TUTTIPHON_DATA="$data" python3 - "$sandbox" <<'PY'
import sys
from pathlib import Path
from app import config, playlists
real = playlists.playlist_dir(config.load_config())   # the real playlist folder – only read
target = Path(sys.argv[1]) / real.name
target.mkdir(exist_ok=True)
if real.is_dir():
    for f in real.iterdir():
        if f.is_file() and not f.name.startswith("."):
            config.write_atomic(target / f.name, config.read_bytes(f))
PY
fi
if [ "$family" = 1 ]; then
  TUTTIPHON_DATA="$data" TUTTIPHON_SHARED_DIR="$(readlink -f "$work")/shared" TUTTIPHON_SANDBOX="$sandbox" python3 - <<'PY'
from app import config
def family(c):   # as POST /api/family, without the Navidrome account (the copy never writes to Navidrome)
    if any(p.get("family") for p in c["personen"]):
        return
    ids = {p["id"] for p in c["personen"]}
    c["personen"].append({"id": next(x for x in ["familie"] + [f"familie-{n}" for n in range(2, 100)] if x not in ids),
                          "name": "Familie", "icon": "i:home", "user": "tuttiphon-test-familie", "family": True,
                          "clean": True, "prefix": "", "likes": {"welten": [], "stile": [], "artists": []},
                          "dislikes": {"artists": [], "genres": []}})
config.update_config(family)
PY
fi
# TUTTIPHON_SHARED_DIR: instance registration and run lock in the work dir instead of the real playlist folder
# TUTTIPHON_SANDBOX: playlists into the work dir, Navidrome only read, no notifications
export TUTTIPHON_DATA="$data" TUTTIPHON_NO_SCHEDULER=1 TUTTIPHON_WEB="$web" \
       TUTTIPHON_SHARED_DIR="$(readlink -f "$work")/shared" TUTTIPHON_SANDBOX="$sandbox"
[ -n "${TUTTIPHON_BASE:-}" ] && export TUTTIPHON_BASE
if [ "$auth" = 1 ]; then
  python3 - "$user" "$samples" <<'PY'
import datetime, secrets, sys
from app import auth, config, localadmin
if not localadmin.configured():   # sign-in needs the local administrator's password – a random one for the copy
    localadmin.set_password("test-" + secrets.token_hex(6))
cfg = config.load_config()
# the account for the "user" role: given, otherwise the first user account of the configuration
user = sys.argv[1] or next((a for a, v in (cfg.get("accounts") or {}).items() if (v or {}).get("role") == "user"), "") \
    or next((p["user"] for p in cfg["personen"] if p.get("user")), "")
print("admin-cookie: tuttiphon=" + auth.make_token(auth.NOTFALL))
def samples(c):
    person = next((p["id"] for p in c["personen"] if (p.get("user") or "").lower() == user.lower()), None)
    world = next((w["id"] for w in c["welten"]), None)
    have = {p["id"] for p in c["playlists"]}
    new = [{"id": "e2e-list", "name": "Test list", "file": "Auto – Test list.nsp", "status": "aktiv"},
           {"id": "e2e-trash", "name": "Test trash", "status": "papierkorb", "deletedAt": datetime.date.today().isoformat()}]
    c["playlists"] += [{"person": person, "welt": world, "stil": "*", **p}
                       for p in new if person and world and p["id"] not in have]
if user and sys.argv[2] == "1":
    config.update_config(samples)
if user:
    print("user-cookie:  tuttiphon=" + auth.make_token(user))
PY
fi
nohup python3 tuttiphon.py serve --port "$port" --no-browser >"$work/server-$port.log" 2>&1 &
pid=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 0.5
  kill -0 "$pid" 2>/dev/null || break
  if [[ "$(ss -Hltnp "sport = :$port")" == *"pid=$pid,"* ]]; then echo "running: http://127.0.0.1:$port/ (log: $work/server-$port.log)"; exit 0; fi
done
kill "$pid" 2>/dev/null || true   # one that only starts too slowly must not stay behind
echo "Start failed – see $work/server-$port.log" >&2; exit 1

#!/usr/bin/env bash
# Run as the Dahj account that owns the deployment.
set -Eeuo pipefail
umask 077

fail() { printf '%s\n' "$*" >&2; exit 1; }
case "$#:${1-}" in
    0:) prepare_only=false ;;
    1:--prepare) prepare_only=true ;;
    *) fail "Usage: $0 [--prepare]" ;;
esac
[[ $(uname -m) == aarch64 ]] || fail 'This deployment expects ARM64 Dahj.'
scratch=/u/scratch2/$(id -un)
root=${DAHJ_ROOT:-$scratch/cs407-deploy}
mountpoint -q /u/scratch2 || fail 'The Dahj scratch mount is unavailable.'
[[ $root == "$scratch/"* && $(realpath -m -- "$root") == "$root" && -d $root && -O $root ]] ||
    fail "Expected an existing deployment directory you own under $scratch."
config=$root/config
data=$root/data
logs=$root/logs
run=$root/run
[[ -f $config/backend.env ]] || fail "Missing $config/backend.env. See DEPLOYMENT.md."
[[ ! -f $config/deploy.conf ]] || source "$config/deploy.conf"
: "${BIND_HOST:=10.168.32.155}" "${BACKEND_PORT:=18080}" "${FRONTEND_PORT:=13000}" "${POSTGRES_PORT:=15432}"
: "${NEXT_PUBLIC_BACKEND_URL:=http://$BIND_HOST:$BACKEND_PORT}"
: "${NODE_BIN:=$root/tools/node/bin}"
: "${DAHJ_UNIT_PREFIX:=chickenfaight}"
for port in "$BACKEND_PORT" "$FRONTEND_PORT" "$POSTGRES_PORT"; do
    [[ $port =~ ^[1-9][0-9]{0,4}$ ]] && (( port >= 1024 && port <= 65535 )) || fail "Invalid port $port"
done
[[ $DAHJ_UNIT_PREFIX =~ ^[a-zA-Z0-9_-]+$ ]] || fail 'Invalid DAHJ_UNIT_PREFIX.'
export PATH="$NODE_BIN:$PATH"
[[ -x $NODE_BIN/corepack && $("$NODE_BIN/node" --version) == v24.* ]] ||
    fail 'Node 24 and Corepack are required. Set NODE_BIN in deploy.conf.'
mkdir -p "$logs" "$run/tmp" "$root/cache" "$root/releases" "$root/tools"
export TMPDIR="$run/tmp" UDOCKER_TMP="$run/tmp" PROOT_TMP_DIR="$run/tmp"
if [[ ${DAHJ_AUTOMATED:-} == 1 ]]; then
    exec >>"$logs/deploy.log" 2>&1
fi
exec 9>"$run/deploy.lock"
flock -n 9 || fail 'A Chicken fAIght deployment is already running.'
cd "$root"

repo=chickenfaight/chickenfaight
api=$DAHJ_UNIT_PREFIX-api
web=$DAHJ_UNIT_PREFIX-web
postgres=$DAHJ_UNIT_PREFIX-postgres

# Refuse to take over ports from the original, manually started deployment.
check_port() {
    local unit=$1 host=$2 port=$3
    if ! systemctl --user is-active --quiet "$unit"; then
        python3 - "$host" "$port" <<'PY'
import errno
import os
import socket
import sys

host, port = sys.argv[1:]
with socket.socket() as sock:
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, int(port)))
    except OSError as error:
        message = f"Cannot bind {host}:{port}: {error}. Check the existing deployment."
        if error.errno == errno.EADDRINUSE and os.environ.get("DAHJ_AUTOMATED") == "1":
            print(f"Waiting for the manual deployment to release its ports. {message}")
            sys.exit(2)
        sys.exit(message)
PY
    fi
}
if ! "$prepare_only"; then
    systemctl --user show-environment >/dev/null
    check_port "$postgres" 127.0.0.1 "$POSTGRES_PORT" &&
        check_port "$api" "$BIND_HOST" "$BACKEND_PORT" &&
        check_port "$web" "$BIND_HOST" "$FRONTEND_PORT" || {
        status=$?
        if [[ $status == 2 ]]; then exit 0; fi
        exit "$status"
    }
fi

# GitHub's global Latest release can be BILC. Consider all published stable app releases.
release=$(python3 - "$repo" <<'PY'
import json
import re
import sys
from urllib.request import urlopen

versions = []
for page in range(1, 21):
    url = f"https://api.github.com/repos/{sys.argv[1]}/releases?per_page=100&page={page}"
    with urlopen(url, timeout=20) as response:
        releases = json.load(response)
    for release in releases:
        match = re.fullmatch(r"app/v(\d+)\.(\d+)\.(\d+)", release["tag_name"])
        if match and not release["draft"] and not release["prerelease"]:
            versions.append(tuple(map(int, match.groups())))
    if len(releases) < 100:
        break
else:
    sys.exit("Too many GitHub release pages to select a version.")
if not versions:
    sys.exit("No published stable app release found.")
print(".".join(map(str, max(versions))))
PY
)
api_health=http://$BIND_HOST:$BACKEND_PORT/health
web_health=http://$BIND_HOST:$FRONTEND_PORT/login
backend_url_hash=$(printf '%s' "$NEXT_PUBLIC_BACKEND_URL" | sha256sum)
checkout=$root/releases/app-$release-${backend_url_hash:0:16}
probe() { curl --noproxy '*' -fsS --max-time 3 "$1" >/dev/null 2>&1; }
if ! "$prepare_only" && [[ -f $run/active-release && $(<"$run/active-release") == "$release" ]] &&
    systemctl --user is-active --quiet "$api" && systemctl --user is-active --quiet "$web" &&
    [[ $(systemctl --user show "$web.service" -p WorkingDirectory --value) == "$checkout/frontend" ]] &&
    systemctl --user is-active --quiet "$postgres" && probe "$api_health" && probe "$web_health"; then
    printf 'App %s is already healthy.\n' "$release"
    exit 0
fi
printf 'Preparing app %s from GitHub.\n' "$release"

export UDOCKER_DIR="$root/tools/udocker" COREPACK_HOME="$root/cache/corepack" XDG_CACHE_HOME="$root/cache"
udocker_venv=$root/tools/udocker-venv
u=$udocker_venv/bin/udocker
if [[ ! -f $udocker_venv/ready || ! -x $u ]]; then
    python3 -m venv "$udocker_venv"
    "$udocker_venv/bin/pip" --disable-pip-version-check install udocker==1.3.17
    "$u" install
    touch "$udocker_venv/ready"
fi
create_container() {
    local name=$1 image=$2
    if [[ ! -L $UDOCKER_DIR/containers/$name ]]; then
        "$u" pull --platform=linux/arm64 "$image"
        "$u" create --name="$name" "$image"
    fi
}
container=api-${release//./-}
create_container "$container" "ghcr.io/chickenfaight/backend:$release"
create_container postgres docker.io/library/postgres:18-bookworm

if [[ ! -f $checkout/.git/dahj-build-ready || ! -f $checkout/frontend/.next/BUILD_ID ]]; then
    if [[ ! -d $checkout/.git ]]; then
        git clone --depth 1 --branch "app/v$release" "https://github.com/$repo.git" "$checkout"
    fi
    (
        cd "$checkout/frontend"
        corepack pnpm install --frozen-lockfile --store-dir "$root/cache/pnpm-store"
        # Cap both Next.js page workers and native build threads on the shared host.
        cpus=$(python3 -c 'import os; print(",".join(map(str, sorted(os.sched_getaffinity(0))[:2])))')
        CIRCLE_NODE_TOTAL=3 NEXT_PUBLIC_BACKEND_URL=$NEXT_PUBLIC_BACKEND_URL \
            taskset -c "$cpus" corepack pnpm build
    )
    touch "$checkout/.git/dahj-build-ready"
fi
if "$prepare_only"; then
    printf 'App %s is prepared. Run again without --prepare to deploy it.\n' "$release"
    exit 0
fi

mkdir -p "$data/postgres" "$data/results"
if [[ ! -s $data/postgres.password ]]; then
    [[ ! -e $data/postgres/18/docker/PG_VERSION ]] ||
        fail "Existing PostgreSQL data requires its password file at $data/postgres.password."
    openssl rand -hex 32 > "$data/postgres.password.new"
    mv "$data/postgres.password.new" "$data/postgres.password"
fi
# Keep the configured app secrets and generate the URL for the local database.
sed -E '/^(APP_ENV|POSTGRES_[A-Z_]+|MATCH_RESULT_DIRECTORY)=/d' "$config/backend.env" > "$run/backend.env.new"
printf '\nAPP_ENV=production\nPOSTGRES_URL=postgresql+psycopg://chickenfaight:%s@127.0.0.1:%s/chickenfaight\nMATCH_RESULT_DIRECTORY=/srv/chickenfaight-results\n' \
    "$(<"$data/postgres.password")" "$POSTGRES_PORT" >> "$run/backend.env.new"

backend_args=(run "--volume=$data/results:/srv/chickenfaight-results" --workdir=/app)
python=/app/.venv/bin/python
if ! "$u" "${backend_args[@]}" "--env-file=$run/backend.env.new" "$container" "$python" -c 'import app.config'; then
    rm -f "$run/backend.env.new"
    fail "Backend configuration check failed for app $release. Review $config/backend.env."
fi

start_service() {
    local unit=$1 workdir=$2
    shift 2
    systemd-run --user --collect --unit="$unit" --working-directory="$workdir" \
        --property=Type=exec --property=Restart=on-failure --property=RestartSec=3s \
        --property="StandardOutput=append:$logs/$unit.log" --property=StandardError=inherit \
        --setenv="PATH=$PATH" --setenv="UDOCKER_DIR=$UDOCKER_DIR" \
        --setenv="COREPACK_HOME=$COREPACK_HOME" --setenv="XDG_CACHE_HOME=$XDG_CACHE_HOME" \
        --setenv="TMPDIR=$TMPDIR" --setenv="UDOCKER_TMP=$UDOCKER_TMP" --setenv="PROOT_TMP_DIR=$PROOT_TMP_DIR" "$@"
}
stop_service() {
    if [[ $(systemctl --user show -p LoadState --value "$1.service") != not-found ]]; then
        systemctl --user stop "$1.service"
    fi
}
wait_ready() {
    local unit=$1
    shift
    for (( attempt=0; attempt<60; attempt++ )); do
        if "$@"; then return; fi
        sleep 2
    done
    fail "$unit did not become ready. Check $logs/$unit.log."
}
pg_ready() {
    systemctl --user is-active --quiet "$postgres" &&
        "$u" run --workdir=/tmp postgres pg_isready -q -h 127.0.0.1 -p "$POSTGRES_PORT" >/dev/null 2>&1
}
if ! systemctl --user is-active --quiet "$postgres"; then
    stop_service "$postgres"
    start_service "$postgres" "$root" "$u" run --workdir=/tmp --user=postgres --containerauth \
        --volume="$data/postgres:/var/lib/postgresql" \
        --volume="$data/postgres.password:/tmp/chickenfaight-password" \
        --env=POSTGRES_PASSWORD_FILE=/tmp/chickenfaight-password \
        --env=POSTGRES_USER=chickenfaight --env=POSTGRES_DB=chickenfaight \
        --env=POSTGRES_INITDB_ARGS=--auth=scram-sha-256 \
        postgres postgres -c listen_addresses=127.0.0.1 -p "$POSTGRES_PORT"
fi
wait_ready "$postgres" pg_ready

# Stop the API before migrating the shared database.
stop_service "$web"
stop_service "$api"
rm -f "$run/active-release"
mv "$run/backend.env.new" "$run/backend.env"
backend_args+=("--env-file=$run/backend.env")
"$u" "${backend_args[@]}" "$container" "$python" -m app.db.migrate
"$u" "${backend_args[@]}" --volume="$checkout/backend/topics.example.txt:/tmp/chickenfaight-topics.txt" \
    "$container" "$python" -m app.db.seed /tmp/chickenfaight-topics.txt
"$u" "${backend_args[@]}" "$container" "$python" -m app.db.seed_models
start_service "$api" "$root" "$u" "${backend_args[@]}" "$container" \
    /app/.venv/bin/uvicorn app.main:app --host "$BIND_HOST" --port "$BACKEND_PORT" --workers 1
wait_ready "$api" probe "$api_health"
start_service "$web" "$checkout/frontend" "$NODE_BIN/corepack" pnpm start --hostname "$BIND_HOST" --port "$FRONTEND_PORT"
wait_ready "$web" probe "$web_health"
printf '%s\n' "$release" > "$run/active-release"
printf 'App %s is healthy at %s and %s.\n' "$release" "$api_health" "$web_health"

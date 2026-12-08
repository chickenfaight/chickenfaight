#!/bin/sh
# Run several copies of the BILC app at once for testing, each its own device with its own
# settings and bilc config: ./dev.sh A B (the default). Pair each to a different account (e.g. a
# normal and a private browser window), offer a model in each, press Start in both, and queue both
# for the BYOM arena to play them against each other. Ctrl-C closes them all.
set -eu
cd "$(dirname "$0")"
[ $# -gt 0 ] || set -- A B
out=../dist/dev
mkdir -p "$out"
(cd .. && go build -o dist/dev/bilc ./cmd/bilc)
go build -o "$out/bilc-app" .

# Start Ollama once for all of them, so no copy owns it and closing one can't stop it.
ollama_pid=
if ! ollama list >/dev/null 2>&1; then
  ollama serve >"$out/ollama.log" 2>&1 &
  ollama_pid=$!
fi

pids=
for name in "$@"; do
  BILC_APP_INSTANCE="$name" BILC_PATH="$PWD/$out/bilc" "$out/bilc-app" &
  pids="$pids $!"
done
trap 'kill $pids $ollama_pid 2>/dev/null || true' INT TERM EXIT
echo "Running BILC app copies: $* (configs in the bilc-instances folder of your config directory)"
wait $pids

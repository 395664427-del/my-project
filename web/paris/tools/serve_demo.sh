#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"   # web/
cd "$ROOT/paris"
if ! curl -s -m 1 http://127.0.0.1:8899/paris/ >/dev/null 2>&1; then
  nohup python3 -m http.server 8899 --directory "$ROOT" >/tmp/paris-web.log 2>&1 &
  echo $! >/tmp/paris-web.pid
  echo "started web 8899"
else
  echo "web 8899 already running"
fi
if ! curl -s -m 1 http://127.0.0.1:8901/health >/dev/null 2>&1; then
  nohup python3 tools/chat_server.py --port 8901 >/tmp/paris-chat.log 2>&1 &
  echo $! >/tmp/paris-chat.pid
  echo "started model bridge 8901"
else
  echo "model bridge 8901 already running"
fi
curl -s -m 2 http://127.0.0.1:8901/health || true
echo
echo "open http://127.0.0.1:8899/paris/"

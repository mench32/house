#!/bin/sh
# Открыть 3D-модель (ПОСЛЕДНЯЯ сборка, build/web) в браузере. Остановить — Ctrl+C.
# Кэш браузера отключён: после ./rebuild.sh достаточно обновить вкладку.
cd "$(dirname "$0")/build/web" || exit 1
PORT=8205
( sleep 1; open "http://localhost:$PORT/" ) &
echo "3D-модель (build/web): http://localhost:$PORT/   (остановить — Ctrl+C)"
exec python3 -c '
import http.server, sys
class H(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
' "$PORT"

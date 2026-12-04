#!/usr/bin/env bash
set -euo pipefail

# :2 is unusable — the coolify-realtime container publishes 6001-6002, and
# TigerVNC treats a busy 60NN as "display :NN already in use".
DISPLAY_NUM=7
GEOMETRY=1920x1080
WEB_PORT=6080
NOVNC_ROOT=/usr/share/novnc
VNC_PORT=$((5900 + DISPLAY_NUM))

usage() {
    echo "usage: $0 {start|stop|status}"
    exit 2
}

tailscale_ip() {
    # Bind to the tailnet only. On 0.0.0.0 this would publish an
    # unauthenticated-transport desktop of the logged-in browser session.
    tailscale ip -4 | head -1
}

start() {
    if [[ ! -f "$HOME/.vnc/passwd" ]]; then
        echo "no VNC password set — run: vncpasswd" >&2
        exit 1
    fi

    if pgrep -f "Xtigervnc :${DISPLAY_NUM}\b" >/dev/null; then
        echo "vncserver :${DISPLAY_NUM} already running"
    else
        vncserver ":${DISPLAY_NUM}" -geometry "$GEOMETRY" -depth 24 -localhost yes
    fi

    local ip
    ip=$(tailscale_ip)

    if pgrep -f "websockify.*:${WEB_PORT}" >/dev/null; then
        echo "websockify already running on ${WEB_PORT}"
    else
        websockify --web="$NOVNC_ROOT" "${ip}:${WEB_PORT}" "localhost:${VNC_PORT}" \
            >"$HOME/.vnc/websockify.log" 2>&1 &
        disown
    fi

    cat <<EOF

open:   http://${ip}:${WEB_PORT}/vnc.html
then:   export DISPLAY=:${DISPLAY_NUM}
        applypilot apply
EOF
}

stop() {
    pkill -f "websockify.*:${WEB_PORT}" || true
    vncserver -kill ":${DISPLAY_NUM}" || true
}

status() {
    pgrep -af "Xtigervnc :${DISPLAY_NUM}\b" || echo "vncserver :${DISPLAY_NUM} not running"
    pgrep -af "websockify.*:${WEB_PORT}" || echo "websockify not running"
}

case "${1:-start}" in
    start) start ;;
    stop) stop ;;
    status) status ;;
    *) usage ;;
esac

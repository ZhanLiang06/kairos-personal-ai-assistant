#!/bin/sh
# Watch whether requests are reaching the tunnel, and whether the origin answers.
# Run this, then reproduce the 502 in your browser, and watch which line moves.
M=http://127.0.0.1:20241/metrics
prev_total=""; prev_err=""
while true; do
    body=$(curl -s --max-time 5 "$M")
    total=$(echo "$body" | grep '^cloudflared_tunnel_total_requests ' | awk '{print $2}')
    err=$(echo "$body"   | grep '^cloudflared_tunnel_request_errors ' | awk '{print $2}')
    codes=$(echo "$body" | grep '^cloudflared_tunnel_response_by_code' | tr '\n' ' ')
    if [ "$total" != "$prev_total" ] || [ "$err" != "$prev_err" ]; then
        echo "$(date +%H:%M:%S)  reached-tunnel=$total  origin-errors=$err"
        echo "            $codes"
        prev_total=$total; prev_err=$err
    fi
    sleep 1
done

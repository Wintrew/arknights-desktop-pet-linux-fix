#!/bin/sh
# Ubuntu 24.04. Start only this transient unit. No reload, boot or firewall changes.
set -eu
cd /opt/deskpet-signaling
test -r server.py && test -r cert.pem && test -r key.pem || exit 1
exec systemd-run --unit=deskpet-signaling --collect \
    -p DynamicUser=yes -p NoNewPrivileges=yes -p ProtectSystem=strict \
    -p ProtectHome=yes -p PrivateTmp=yes -p PrivateDevices=yes \
    -p MemoryMax=96M -p CPUQuota=20% -p TasksMax=8 -p LimitNOFILE=512 \
    -p Restart=on-failure -p RestartSec=5s \
    -p SocketBindDeny=any -p SocketBindAllow=ipv4:tcp:45940 \
    -p LoadCredential=tls.key:/opt/deskpet-signaling/key.pem \
    /usr/bin/python3 -I -B /opt/deskpet-signaling/server.py --bind 0.0.0.0 --port 45940 \
    --cert /opt/deskpet-signaling/cert.pem --key /run/credentials/deskpet-signaling.service/tls.key

#!/bin/sh
# Start PDA. When started as root (NOMAD's default), make sure the data folder is writable,
# then drop to the unprivileged "pda" user. It keeps the "root" group because NOMAD's File
# Browser saves uploaded books readable by that group only. CPU priority is lowered too (inside this container; see neighbours.py).
set -e
mkdir -p "${PDA_DATA:-/data}"
if [ "$(id -u)" = "0" ]; then
  chown pda:pda "${PDA_DATA:-/data}"
  exec setpriv --reuid=pda --regid=pda --groups=pda,root nice -n "${PDA_NICE:-10}" python /app/server.py
fi
exec nice -n "${PDA_NICE:-10}" python /app/server.py

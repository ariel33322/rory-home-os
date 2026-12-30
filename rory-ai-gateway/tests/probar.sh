#!/bin/sh
# Todo sin red externa, salvo el cifrado de claves, que necesita el systemd del usuario (tampoco usa red).
cd "$(dirname "$0")/.." || exit 1
export PYTHONDONTWRITEBYTECODE=1 PYTHONWARNINGS=error::ResourceWarning
.venv/bin/python -m unittest tests.test_gateway.ClavesT tests.test_enlace_echo.ClaveT tests.test_tuya.ClavesT || exit 1
SIN_CREDS=1 exec unshare -rn sh -c 'ip link set lo up && exec .venv/bin/python -m unittest tests.test_monitor tests.test_gateway tests.test_hooks tests.test_escritorio tests.test_enlace_echo tests.test_tuya'

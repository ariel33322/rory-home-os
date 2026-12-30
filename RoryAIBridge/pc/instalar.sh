#!/usr/bin/env bash
# Pone Armidel en el menú de aplicaciones del usuario. Para quitarla: ./instalar.sh --quitar
set -euo pipefail
A="$(dirname "$(realpath "$0")")"; D="${XDG_DATA_HOME:-$HOME/.local/share}/applications/armidel.desktop"
if [ "${1:-}" = --quitar ]; then rm -f "$D"; echo "Quitada del menú"; exit; fi
chmod +x "$A/armidel.py"; mkdir -p "$(dirname "$D")"
cat > "$D" <<FIN
[Desktop Entry]
Type=Application
Name=Armidel
GenericName=Chat con Codex y Claude
Comment=Los chats de tus proyectos, unidos con el teléfono
Icon=$A/recursos/logo.png
Exec="$A/armidel.py"
Terminal=false
Categories=Network;InstantMessaging;
Keywords=Rory;Claude;Codex;IA;chat;puente;
StartupWMClass=armidel
FIN
desktop-file-validate "$D"; echo "Instalada: $D"

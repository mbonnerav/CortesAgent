#!/bin/sh
# Painel em segundo plano + agente numa tela virtual (o TikTok exige navegador com tela). Reinicia se o agente cair.
set -u
mkdir -p dados logs tmp prontos postados descartados trabalho backups
python painel.py --sem-abrir &
while true; do
  xvfb-run -a --server-args="-screen 0 1280x900x24" python agente.py
  echo "Agente parou. Reiniciando em 30s..."
  sleep 30
done

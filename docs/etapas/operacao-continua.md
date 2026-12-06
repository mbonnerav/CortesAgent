# Operação contínua: avisos, vigia, backup e duração mínima

**Por que existe:** em dezembro/2026 a postagem ficou irregular (6 posts num dia, nenhum em outros). A causa era o agente
parado: o PC desligado ou reiniciado e ninguém percebia. Esta etapa faz o agente voltar sozinho e avisar quando precisa de você.

- **Avisos no WhatsApp** (`ativar_whatsapp.py`): pelo CallMeBot, só para o seu próprio número. Salve o contato
  +34 644 51 95 23, mande "I allow callmebot to send me messages", receba a apikey e rode
  `python ativar_whatsapp.py 55DDDNUMERO APIKEY`. Funciona junto com o ntfy (ou sozinho); o vigia também avisa por ele.
- **Avisos no celular** (`cortes/servicos/avisos.py`, `ativar_avisos.py`): usa o ntfy.sh. O tópico é um nome secreto
  aleatório guardado em `NTFY_TOPIC` no `.env`. O agente manda os alertas de erro do painel (postagem sem confirmação,
  postagem falhou, chave recusada...). O mesmo aviso só se repete depois de 6 h. Textos só de estado, sem chave nem link.
- **Vigia** (`vigia.py`, tarefa criada por `instalar_autostart.bat`): a cada 10 min vê se o log parou há mais de 25 min
  e avisa. Também avisa quando o agente volta. Se o PC estiver desligado, nada aqui avisa: para isso precisa de um servidor.
- **Início automático:** `instalar_autostart.bat` cria a tarefa `AgenteCortes` (abre o `iniciar.bat` ao entrar no Windows).
- **Backup diário** automático (mesma ação do botão no painel): `backups/`, 14 mais novos, sem o `.env`.
- **Duração mínima 61 s:** nos 35 posts medidos, os de menos de 45 s tiveram média de 138 views (vários com 0 a 4) e os de
  61 s ou mais, cerca de 325. O mínimo subiu de 40 para 61 s no `config.yaml`.
- **Testes automáticos:** `.github/workflows/testes.yml` roda a suíte a cada envio ao GitHub.

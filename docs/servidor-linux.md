# Rodar no servidor (VPS Linux)

> **Estado (06/12/2026):** a imagem foi construída e testada num VPS Hostinger KVM 2 (Ubuntu 24.04, 2 vCPU, 8 GB,
> Docker 29). Dentro dela conferi ffmpeg, Deno, Google Chrome, Xvfb, as bibliotecas Python e o catálogo de IAs.
> **Ainda não rodou um ciclo completo no servidor** (falta enviar as chaves, os cookies e o banco de dados).

## Antes de contratar ou subir: 3 riscos reais
1. **YouTube costuma bloquear IP de datacenter.** O `yt-dlp` pode falhar com "Sign in to confirm you're not a bot". O caminho
   é exportar os cookies do YouTube do seu navegador e apontar `cookies_navegador`/arquivo no `config.yaml`. Se mesmo assim
   bloquear, um VPS "residencial" ou ficar no PC de casa é a saída.
2. **O TikTok desconfia de IP de datacenter e de login novo.** O agente posta abrindo um navegador de verdade (numa tela
   virtual no servidor). Faça o login no PC (`login_tiktok.bat`), exporte o `cookies_tiktok.txt` e copie para o servidor.
   Se o TikTok pedir verificação, ela só aparece lá e você não vai ver. Comece com poucos posts e acompanhe.
3. **Servidor ligado 24 h é o que resolve os dias sem postar** (PC desligado), mas não resolve 1 e 2.

## Passo a passo (servidor com Docker e Docker Compose)
```bash
git clone https://github.com/mbonnerav/CortesAgent.git && cd CortesAgent
cp .env.exemplo .env            # preencha as chaves de IA e TIKTOK_SESSIONID (ou use o cookies_tiktok.txt)
touch cookies_tiktok.txt        # precisa existir, mesmo vazio (o Docker cria uma PASTA se faltar)
mkdir -p dados logs backups prontos postados descartados trabalho
docker compose up -d --build
docker compose logs -f
```
- **Painel:** só escuta em `127.0.0.1` do servidor. Do seu PC: `ssh -L 8765:127.0.0.1:8765 usuario@servidor` e abra
  `http://localhost:8765`. Não abra a porta 8765 para a internet.
- **Porta de IA (`:8767`)** não é publicada: continua só dentro do contêiner.
- **Dados:** ficam em `dados/`, `logs/` e `backups/` ao lado do projeto. Para levar o histórico do PC, copie `dados\*.db`
  antes de subir (com o agente do PC parado).
- **Atualizar:** `git pull && docker compose up -d --build`.
- **Avisos no celular:** rode `docker compose exec agente python ativar_avisos.py`.
- **Encoder:** no servidor não há placa de vídeo AMD; o `encoder: "auto"` cai sozinho para `libx264`, mais lento.
  Se o servidor for fraco (1 vCPU), a transcrição e o render demoram: prefira 4 vCPU e 8 GB de RAM.
- **Dois agentes ao mesmo tempo** (PC e servidor) postariam em dobro: desligue o do PC antes.

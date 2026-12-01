# ADR-002 — Segredos fora do código (`.env`)

**Data:** 01/12/2026 · **Status:** Aceito

## Contexto
As chaves de API (Groq, Groq 2, freellmapi) e o `sessionid` do TikTok estavam escritos direto no
`config.yaml`. Esse arquivo foi junto no zip do Google Drive. Quem tiver o zip tem as chaves — e pode
gastar a cota grátis ou postar na conta @mbtake99. Com Git (ADR-001), o risco aumenta: tudo que está no
histórico fica lá para sempre, mesmo se apagado depois.

## Decisão
Separar **comportamento** de **segredo**:
- `config.yaml` = como o agente se comporta (horários, durações, temas). Vai para o Git.
- `.env` = os segredos, uma linha `NOME=valor` por chave. **Nunca** vai para o Git (está no `.gitignore`).
- No `config.yaml`, o lugar de um segredo é marcado como `${NOME}`, ex.: `groq_api_key: "${GROQ_API_KEY}"`.
- Um único arquivo lê os dois e junta: `cortes/config.py`. Todo o resto do sistema pede a configuração
  para ele — ninguém mais abre o `config.yaml` direto.
- `.env.exemplo` mostra quais nomes existem, sem valores, e esse vai para o Git.

Para pôr uma chave nova: abra `.env` no Bloco de Notas, cole depois do `=`, salve, reinicie o agente.

## Alternativas consideradas
- **Deixar no config.yaml e não versionar o config** — perde o histórico das configurações de comportamento,
  que é justamente o que mais muda.
- **Cofre de senhas do Windows / serviço de segredos** — mais seguro, mas complexo demais para um agente local.
- **Variáveis de ambiente do Windows** — continuam funcionando (têm prioridade sobre o `.env`), mas são
  difíceis de editar e de ver.

## Consequências
- Pode compartilhar o projeto (ou mostrar o código para uma IA) sem expor as chaves.
- Existe um ponto único que sabe ler configuração — padrão que a fase 2 aproveita.
- Custo: um arquivo a mais para lembrar. Se o `.env` sumir, o agente para com a mensagem
  "Falta GROQ_API_KEY no .env" em vez de um erro confuso.
- **As chaves antigas já vazaram para o Drive**: gere chaves novas e cole no `.env`.

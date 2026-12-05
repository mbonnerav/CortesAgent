# ADR-006 — Postagem sem confirmação não é sucesso; painel só obedece a ele mesmo

**Data:** 05/12/2026

## Problema
- Sem confirmação do TikTok o corte virava "postado" e o vídeo era apagado.
- Um corte que falhava ficava na fila e era tentado de novo sem limite.
- Outro site aberto no navegador podia mandar comandos ao painel local.

## Decisão
- Novo estado `verificar`: clicou em Publicar sem confirmação. O arquivo fica no PC e não há repost automático.
  Sai dele pelo painel ("Está no TikTok" / "Não foi") ou sozinho, quando a legenda aparece no perfil.
- 3 erros no mesmo corte → `falhou`. Depois de cada erro a postagem espera 30 min, dobrando até 6 h.
  "Postar agora" ignora a espera.
- Painel: sem chave, só aceita `Host` local; comandos exigem JSON e mesma origem.

## Alternativa descartada
Repostar quando não há confirmação: arrisca vídeo duplicado no canal.

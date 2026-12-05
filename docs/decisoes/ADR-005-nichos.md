# ADR-005 — Nichos: GTA 6 + Mistérios reais (e meta por curtidas)

**Data:** 01/12/2026 · **Status:** Aceito

## Contexto
O canal tinha um "foco" único (GTA 6 + bug/mistério/teoria). Os dados de 24 posts mostraram que cortes de lendas e
mistérios da vida real rendiam perto da média mesmo entrando "por engano" pelo tema "GTA 6 lendas urbanas" — e esse
engano era um furo: nada conferia se o vídeo-fonte era mesmo do assunto do tema. As legendas prometiam "Parte 2 se
passar de 250 views", algo que o público não controla.

## Decisão
1. **Nichos em vez de foco** (`agente.nichos`). Cada nicho tem palavras (`grupos`), `excluir`, `peso`,
   `fonte_precisa`, `hashtags` e `descricao` (o que a IA revisora lê sobre o canal).
2. **Sorteio em dois passos:** primeiro o nicho pelo peso (GTA 6 70%, Mistérios reais 30%), depois o tema dentro
   dele pelo desempenho, como antes. Sem isso o nicho com mais temas engoliria o outro.
3. **A fonte tem que ser do nicho do tema** (título, descrição ou tags). Vídeo de caça-fantasma real não entra por
   tema de GTA, e vídeo de jogo não entra por tema de mistério real.
4. **Sem tragédia real:** a regra de segurança "tragédia ou morte real" continua. Por isso o nicho é lendas,
   assombração, OVNI, casos sem explicação — e não desaparecimentos ou crimes de pessoas reais.
5. **Meta por curtidas na legenda:** "❤️ Bateu 10 curtidas, sai a PARTE 2!" (`serie.CURTIDAS_PARTE2`). O agente
   cumpre o que promete: a próxima parte sai com 10 curtidas ou 250 views. 10 curtidas ≈ 250 views no canal (taxa
   mediana de 1 curtida a cada 28 views) — mesma exigência, mas pedindo algo que o público faz na hora.

## Alternativas consideradas
- **Tirar o foco** e deixar o agente variar à vontade — já foi testado no início e espalhou o canal em podcast,
  construção e filmes que deram 0 views.
- **Um canal separado para mistérios** — mais limpo para o algoritmo, mas divide a audiência que ainda é pequena.
- **Meta de curtidas alta (100)** — inalcançável hoje; promessa que nunca se cumpre ensina o público a ignorar.

## Consequências
- O peso de cada nicho é ajustável no `config.yaml`; quando houver posts medidos de mistério, a decisão de aumentar
  ou baixar a fatia passa a ser por dado.
- Mais fontes vão ser recusadas com o motivo "não é sobre GTA 6" — visível no Registro do painel.

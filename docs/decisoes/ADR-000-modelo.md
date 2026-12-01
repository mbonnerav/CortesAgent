# ADR-000 — Modelo de registro de decisão

> **ADR** = *Architecture Decision Record* (registro de decisão de arquitetura).
> É uma página curta que responde: **o que decidimos, por quê, e o que mais poderia ter sido feito.**
> Código mostra *o que* o sistema faz. O ADR guarda *por que* ele é assim — a parte que se perde
> primeiro e que ninguém consegue adivinhar lendo o código depois.

Regras:
- Um arquivo por decisão, numerado (`ADR-001`, `ADR-002`…). Nunca se apaga um ADR.
- Mudou de ideia? Escreve um ADR novo que diz "substitui o ADR-00X" e marca o antigo como **Substituído**.
- No máximo uma página. Se precisa de mais, a decisão está grande demais: quebre.

---

# ADR-00X — Título curto da decisão

**Data:** DD/MM/AAAA · **Status:** Proposto | Aceito | Substituído por ADR-00Y

## Contexto
Qual problema existia? O que estava acontecendo que obrigou a decidir algo?

## Decisão
O que foi decidido, numa frase. Depois, os detalhes que importam.

## Alternativas consideradas
- **Opção A** — por que não.
- **Opção B** — por que não.

## Consequências
- O que fica melhor.
- O que fica pior ou mais trabalhoso (toda decisão tem custo — se não achou nenhum, procure de novo).

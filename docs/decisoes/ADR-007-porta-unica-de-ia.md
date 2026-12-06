# ADR-007 — Porta única de IA com catálogo próprio de provedores gratuitos

**Data:** 06/12/2026 · **Status:** Aceito

## Contexto
O rodízio de IAs (ADR-003) funcionava, mas dependia de lista manual de modelos e de chaves que quase ninguém tinha:
só a Groq funcionava e um único modelo forte segurava a produção. O log mostrava dezenas de "no limite", em boa
parte por limite de tokens **por minuto**. Também faltava uma forma de outros programas usarem o mesmo rodízio.

## Decisão
1. **Catálogo próprio** (`catalogo_ia.yaml`) dos provedores gratuitos, cada um com a data da conferência.
2. **Descoberta automática** dos modelos de cada chave, com cache de um dia.
3. **Limites por chave** (minuto/dia) contados antes de enviar, com estimativa de tokens e janela de contexto.
4. **Roteador** por prioridade e desempenho; a regra "forte nunca cai para fraco" do ADR-003 continua.
5. **Teste diário das chaves** e aviso no painel.
6. **Porta HTTP local** (`/v1`, formato OpenAI) com chave única `MBTAKE_API_KEY`, sobre o **mesmo** `LLM`.
7. O agente chama o `LLM` **dentro do processo**, sem passar pela porta: ele nunca depende de um processo extra.

## Alternativas consideradas
- **Embutir o freellmapi:** mais provedores de graça, mas exige Node e outro processo (já ficou fora do ar aqui),
  o catálogo vem de um site externo (a versão grátis recebe uma cópia com cerca de 30 dias de atraso) e escolhe o
  modelo sozinho, o que quebraria a regra de forte/fraco. Continua possível como um provedor a mais.
- **Híbrido:** adiado; só vale se alguém pedir.

## Consequências
- Cadastrar uma chave basta: modelos e limites vêm sozinhos. Mais chaves = menos espera.
- O catálogo envelhece: por isso `verificado_em` e o aviso de 60 dias no painel.
- Provedores que não falam o formato OpenAI ficam de fora. A conferência de hoje tirou GitHub Models, Mistral e Cloudflare.
- Limites do catálogo são do plano grátis; quem tem plano melhor pode sobrepô-los em `ia.provedores[].limites`.
- Sem streaming e sem imagem/voz nesta versão.

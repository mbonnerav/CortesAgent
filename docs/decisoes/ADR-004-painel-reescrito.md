# ADR-004 — Painel reescrito: separar o que lê do que muda

**Data:** 01/12/2026 · **Status:** Aceito

## Contexto
O painel antigo era um `painel.py` de 550 linhas (consultas, ações, servidor e regras misturados, rotas numa
escada de `if`) e um HTML de 36 KB. Faltava controle: nenhuma configuração mudava pelo painel, não dava para ver
em que etapa o agente estava, nada sobre IAs, cota, séries ou qual modelo escolheu cada corte.

## Decisão
1. **Ler e mudar em arquivos diferentes** (`dados.py` só lê, `acoes.py` só muda). É o padrão chamado
   *CQRS* em sistemas grandes, na versão mais simples possível: quando algo dá errado, você sabe onde procurar.
2. **Rotas numa tabela** (`ROTAS`) em vez de `if/elif`. Rota nova = uma linha.
3. **Configuração com contrato**: cada campo editável tem tipo, limite e explicação (`CAMPOS`). O painel monta o
   formulário a partir disso; nada fora da lista pode ser mudado (segredos nunca).
4. **A linha de produção é a tela principal** — o mesmo desenho do design da reestruturação.
5. **Sem framework de front-end**: um HTML só, sem build, servido pela biblioteca padrão do Python. O agente roda
   num PC comum e nada precisa ser instalado.

## Alternativas consideradas
- **Remendar o painel antigo** — mais rápido, mas mantém a mistura que dificultava achar qualquer coisa.
- **React/Vue + API separada** — melhor para telas muito grandes, mas exige Node e build no PC; desproporcional.
- **Streamlit/Gradio** — rápido de fazer, mas pesado, difícil de deixar com a cara do canal e ruim no celular.

## Consequências
- Cada pedaço tem teste; a camada de dados é testada contra uma cópia dos bancos reais.
- A etapa atual ainda é deduzida do texto do log (`etapa.py`). Quando a fase 4 separar as etapas em módulos, cada
  uma vai registrar início e fim no banco e esse arquivo fica simples.
- O HTML antigo da raiz não é mais usado.

# ADR-001 — Git em vez de cópias da pasta

**Data:** 01/12/2026 · **Status:** Aceito

## Contexto
O projeto guardava versões antigas copiando a pasta inteira: `backup_20261121`, `backup_20261122`,
`backup_20261124`. Isso tem três problemas:
1. Não diz **o que mudou** entre uma cópia e outra, nem **por quê**.
2. Ocupa espaço e mistura versões velhas com o código atual (fácil editar o arquivo errado).
3. Quando o PC foi formatado, só sobrou o que estava num zip do Google Drive.

## Decisão
Usar **Git**, o controle de versão que praticamente todo projeto de software do mundo usa.
- Instalado **portátil** em `bin\git` (nada no C:), por `scripts\git_instalar.bat`.
- Cada mudança vira um **commit**: um "ponto de salvamento" com data, autor e uma frase dizendo o que mudou.
- O arquivo `.gitignore` lista o que **não** entra no histórico: segredos, banco, vídeos, venv, logs.
  Regra: entra no Git o que é **o programa**; fica fora o que o programa **produz** ou **baixa**.

Comandos do dia a dia (dentro de `D:\CortesAgent`):
```
scripts\git.bat log --oneline        ← lista os pontos de salvamento
scripts\git.bat diff                 ← o que mudou desde o último
scripts\commit.bat "o que mudou"     ← salva um ponto novo
```

## Alternativas consideradas
- **Continuar copiando pastas** — não registra o porquê; já falhou.
- **Só o Google Drive** — guarda arquivos, não histórico de mudanças; sincroniza o banco e os vídeos junto.
- **Git instalado normal (no C:)** — funciona, mas vai contra a regra de manter tudo no D:.

## Consequências
- Qualquer mudança pode ser desfeita voltando a um commit anterior. Isso permite reestruturar sem medo.
- O histórico vira documentação: `git log` conta a história do projeto.
- As pastas `backup_*` deixam de ser necessárias.
- Custo: o histórico mora só neste PC. Se o disco morrer, perde-se o histórico (o código pode ser
  recuperado do Drive). Próximo passo natural: um repositório **privado** no GitHub como cópia remota.

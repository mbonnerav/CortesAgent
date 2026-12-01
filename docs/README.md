# Agente de Cortes — Mb Take (@mbtake99)

Agente que roda sozinho no PC: acha vídeos de **GTA 6 (bugs e mistérios)** no YouTube, escolhe os melhores
momentos com IA, gera o vídeo vertical com legenda, posta no TikTok, mede as views e aprende quais temas
funcionam. Vídeo que passa de 250 views ganha Parte 2 (e Parte 3).

> **Status:** em reestruturação. Fase 0 (casa nova) concluída.
> Plano completo: [`superpowers/specs/2026-12-01-reestruturacao-design.md`](superpowers/specs/2026-12-01-reestruturacao-design.md)

## Dia a dia

| Quero… | Faça |
|---|---|
| Ligar o agente | duplo clique em `iniciar.bat` (ele também liga sozinho com o Windows) |
| Desligar | feche a janela "Agente de Cortes" |
| Ver o que ele está fazendo | painel: http://localhost:8765 · ou `logs\agente.log` |
| Testar um ciclo sem deixar rodando | `testar.bat` |
| Cortar um vídeo específico | `cortar_video.bat` |
| Testar cortes sem postar | `testar_cortes.bat` (resultado em `teste\`) |
| Atualizar yt-dlp e bibliotecas | `atualizar.bat` |
| Logar de novo no TikTok | `login_tiktok.bat` |
| Pôr uma chave de IA nova | abra `.env` no Bloco de Notas, cole depois do `=`, reinicie |
| Ver o histórico de mudanças | `scripts\git.bat log --oneline` |
| Salvar um ponto de mudança | `scripts\commit.bat "o que mudou"` |

## Onde fica cada coisa (hoje — muda nas próximas fases)

```
D:\CortesAgent\
├── agente.py            ← o loop principal (vai ser quebrado em etapas na fase 4)
├── cortes\              ← módulos: fontes (YouTube/TikTok), ia, render, postar, serie, temas, duracao, config
├── painel.py / .html    ← painel web (porta 8765) e acesso pelo celular
├── ferramentas\         ← scripts avulsos (corrigir_caminhos)
├── scripts\             ← git_instalar, git, commit, migrar
├── testes\              ← testes automáticos (pytest)
├── config.yaml          ← comportamento: horários, durações, temas, provedores de IA
├── .env                 ← SEGREDOS (chaves, sessionid) — fora do Git
├── .env.exemplo         ← modelo do .env, sem valores
├── docs\                ← esta documentação
│   └── decisoes\        ← ADRs: por que o projeto é como é
└── (fora do Git) dados\ prontos\ postados\ logs\ venv\ ffmpeg\ bin\ perfil_tiktok\ cache\ tmp\
```

## Segredos (`.env`)

| Variável | Para quê | Onde pegar |
|---|---|---|
| `GROQ_API_KEY` | IA principal + transcrição reserva | console.groq.com → API Keys |
| `GROQ2_API_KEY` | segunda conta Groq (outra cota) | idem, outra conta |
| `CEREBRAS_API_KEY` | IA extra no rodízio (1 mi tokens/dia) | cloud.cerebras.ai |
| `GEMINI_API_KEY` | IA extra no rodízio | aistudio.google.com/apikey |
| `OPENROUTER_API_KEY` | IA extra, último recurso | openrouter.ai/keys |
| `FREELLMAPI_KEY` | roteador local (a ser removido na fase 3) | — |
| `TIKTOK_SESSIONID` | ler views/comentários e postar | ver `docs\LEIA-ME-antigo.txt`, item 3 |

Chave vazia = provedor pulado no rodízio. Só a `GROQ_API_KEY` é obrigatória.

## Decisões (ADRs)

- [ADR-000](decisoes/ADR-000-modelo.md) — o que é um ADR e o modelo
- [ADR-001](decisoes/ADR-001-git-em-vez-de-copias.md) — Git em vez de cópias da pasta
- [ADR-002](decisoes/ADR-002-segredos-fora-do-codigo.md) — segredos fora do código

## Testes

Rodam com `venv\Scripts\python.exe -m pytest testes` (pytest entra no venv na fase 6).

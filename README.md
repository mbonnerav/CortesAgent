# 🎬 Agente de Cortes — cortes automáticos de YouTube para TikTok com IA

Agente em **Python** que roda no seu PC: encontra vídeos no YouTube, escolhe os melhores momentos com **IA**,
gera o vídeo vertical (9:16) com **legenda palavra a palavra**, posta no **TikTok**, mede o resultado e
aprende quais temas funcionam. Quando um corte vai bem, faz a **Parte 2** e a **Parte 3**.

Usa provedores de IA com plano gratuito e transcrição local com Whisper.

## O que ele faz

```
buscar tema ─► achar vídeo ─► transcrever ─► IA escolhe ─► renderizar ─► IA revisa ─► postar ─► medir
     ▲                                                                                          │
     └──────────────────────── insiste no que dá view, abandona o que não dá ◄──────────────────┘
```

- **Escolha dos momentos** pelos trechos mais reassistidos e pela nota da IA (gancho, curiosidade, virada)
- **Revisor de IA**: corte reprovado não vai para a fila
- **Edição automática**: formato vertical, enquadramento pelo rosto, corte de silêncios, teaser e legenda
- **Séries** Parte 1/2/3 conforme curtidas e views
- **Rodízio de IAs gratuitas** (Groq, Cerebras, Gemini, OpenRouter, NVIDIA): descobre os modelos de cada chave, conta o limite de cada uma e troca sozinho
- **Porta única de IA**: uma chave e um endereço local no formato da OpenAI para usar o mesmo rodízio em qualquer programa
- **Painel web** local para acompanhar, aprovar, editar e configurar
- **Postagem segura**: limite por dia, intervalo entre posts e nada de repost sem confirmação
- Dá **crédito ao canal original** na legenda

## Requisitos

- Windows 10 ou 11 e Google Chrome
- Uma chave gratuita da [Groq](https://console.groq.com/keys)
- Uma conta no TikTok

O instalador baixa Python 3.12, FFmpeg e Deno se for preciso.

## Instalação

1. Baixe o projeto (`git clone` ou *Code → Download ZIP*).
2. Rode `instalar.bat`. Atenção: ele também **configura o agente para abrir junto com o Windows**
   (para desfazer: `Win+R` → `shell:startup` → apague `AgenteCortes.bat`).
3. Preencha o arquivo `.env` (veja abaixo).
4. Em `config.yaml`, troque o usuário do TikTok, o `sec_uid` (deixe `""`) e os temas pelos seus.
5. Rode `testar_cortes.bat` para gerar um corte **sem postar** (resultado em `teste\`).
6. Rode `iniciar.bat` e abra o painel em <http://localhost:8765>.

Quer revisar tudo antes de ir ao ar? Em `config.yaml`, use `aprovacao_manual: true`.

## Chaves e login

| No `.env` | Obrigatória? | Onde pegar |
|---|---|---|
| `GROQ_API_KEY` | sim | console.groq.com → API Keys |
| `CEREBRAS_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ2_API_KEY` | não | sites de cada provedor |
| `TIKTOK_SESSIONID` | para postar | tiktok.com logado → `F12` → *Aplicativo* → *Cookies* → `sessionid` |

Outra forma de entrar no TikTok: `login_tiktok.bat`.
**Nunca publique seu `.env` nem arquivos de cookies.** Eles já estão no `.gitignore`.

## Comandos do dia a dia

| Arquivo | Para quê |
|---|---|
| `iniciar.bat` | liga o agente |
| `painel.bat` | abre o painel |
| `testar_cortes.bat` | gera cortes sem postar |
| `testar.bat` | roda **um ciclo real** (pode postar) |
| `cortar_video.bat "link"` | corta um vídeo específico |
| `atualizar.bat` | atualiza yt-dlp e bibliotecas |
| `instalar_autostart.bat` | roda uma vez: o agente abre sozinho ao entrar no Windows e um vigia confere a cada 10 min se ele está vivo |
| `python ativar_avisos.py` | liga os avisos no celular (app ntfy, grátis): erro de postagem, chave recusada, agente parado |

## Tecnologias

Python · SQLite · FFmpeg · yt-dlp · faster-whisper · OpenCV · Playwright (tiktok-uploader) · HTML/JS sem build

## Documentação

- [Operação e estrutura](docs/README.md)
- [Painel](docs/etapas/painel.md) · [Serviço de IA](docs/etapas/servico-llm.md) · [Porta única e rodízio gratuito](docs/etapas/porta-unica-ia.md)
- [Decisões de arquitetura (ADRs)](docs/decisoes/)
- [Plano de reestruturação](docs/superpowers/specs/2026-12-01-reestruturacao-design.md)

Testes: `venv\Scripts\python.exe -m pip install pytest` e depois `venv\Scripts\python.exe -m pytest testes`.

## Uso responsável

Corte apenas vídeos que você tem autorização para usar. Dar crédito **não** substitui a permissão do criador.
Automatizar postagens pode violar os termos do TikTok e do YouTube e levar a bloqueio da conta.
O uso é por sua conta e risco.

## Licença

[MIT](LICENSE)

# Estilo de edição do Mb Take

Documento vivo: toda regra nova vem de um erro ou acerto num vídeo real (ciclo "erros e acertos" do Edit Labs AI).
Mudou o visual? Anote aqui o porquê e a data.

## Base (dez/2026, rodada 1 — regras copiadas do Edit Labs AI, paullabs/edit-labs-ai)

| Item | Regra | Onde no código |
| --- | --- | --- |
| Quadro | vídeo inteiro na largura (sem recorte de rosto), fundo desfocado | `video.layout: inteiro` |
| Legenda | 1-2 palavras por bloco, troca seca no tempo da palavra, branca com sombra, nunca atravessa um corte | `render._grupos_legenda`, `gerar_ass` |
| Ênfase | no máximo 3 por clipe, espaçadas ≥ 3 s; sozinha no bloco, itálico serifado ~2x maior; cor só nas 2 primeiras | `palavras_enfase`, estilo `Enfase` |
| Zoom | push lento 3,5%; punch-in de 8% que segura ~1,4 s só nas ênfases; sem zoom alternado | `impacto_zoom`, `punch_in: 0` |
| Tremida | só no gancho do começo | `tremida` |
| Som | efeitos ~16 dB abaixo da voz; master -14 LUFS, pico -1,2 dBTP; fade de 100 ms no fim | passada de áudio em `renderizar` |
| Margem segura | texto entre x 80-960 e y 260-1420 (embaixo a interface do TikTok cobre) | posições em `renderizar` |
| Sem barra de progresso | | `barra_progresso: false` |

## Erros que viraram regra

- 12/12: zoom de impacto de 0,45 s em toda palavra-chave lia como tique → punch-in que segura (regra acima).
- 12/12: palavra falada pintada de verde o tempo todo matava o destaque → cor só na ênfase.
- 12/12: recorte "ROSTO" mostrava só 30% da tela → `layout: inteiro`.
- 12/12: capa própria travava o botão Publicar do TikTok → `capa: false`.
- 12/12: revisor reprovava vídeo de youtuber (Caçadores de Lendas) como "obra de terceiros" → vídeos de youtubers, podcasts e vlogs são permitidos com crédito; bloqueio de obra com dono só para TV, cinema, música e esporte.

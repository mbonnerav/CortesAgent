"""Limites por chave: estima o tamanho do pedido ANTES de enviar e diz se a vaga tem folga agora.

Os limites vêm do catálogo (o que o provedor publica); o que ele não publica o agente aprende pelos
cabeçalhos x-ratelimit (cota.py). Aqui só se conta: a tabela `ia_uso` guarda uma linha por chamada nas últimas 24 h.
"""
import math
import time

MINUTO = 60
DIA = 86400


def estimar_tokens(sistema: str, usuario: str, saida_max: int = 1500) -> int:
    """~3 caracteres por token (português) + o espaço reservado para a resposta."""
    return math.ceil((len(sistema or "") + len(usuario or "")) / 3) + saida_max


def nunca_cabe(limites: dict, tokens: int) -> bool:
    """Pedido maior que o limite por minuto ou por dia: nenhuma espera resolve."""
    return any(limites.get(k) is not None and tokens > limites[k] for k in ("tpm", "tpd"))


class Limites:
    def __init__(self, db, agora=time.time):
        self.db, self.agora = db, agora

    def registrar(self, vaga: str, tokens: int) -> None:
        agora = self.agora()
        self.db.x("DELETE FROM ia_uso WHERE ts < ?", agora - DIA)
        self.db.x("INSERT INTO ia_uso(vaga, ts, tokens) VALUES(?,?,?)", vaga, agora, int(tokens or 0))

    def _janela(self, vaga: str, segundos: int):
        r = self.db.q("SELECT COUNT(*) n, COALESCE(SUM(tokens),0) t, MIN(ts) primeiro FROM ia_uso "
                      "WHERE vaga=? AND ts > ?", vaga, self.agora() - segundos)[0]
        return r["n"], r["t"], r["primeiro"]

    def uso(self, vaga: str) -> dict:
        rm, tm, _ = self._janela(vaga, MINUTO)
        rd, td, _ = self._janela(vaga, DIA)
        return {"rpm": rm, "tpm": tm, "rpd": rd, "tpd": td}

    def espera_ate(self, vaga: str, limites: dict, tokens: int) -> float:
        """Instante em que a vaga terá folga para `tokens` (0 = já tem). Aproximação: libera quando a
        chamada mais antiga da janela estourada sair dela."""
        quando = 0.0
        for seg, req, tok in ((MINUTO, "rpm", "tpm"), (DIA, "rpd", "tpd")):
            n, t, primeiro = self._janela(vaga, seg)
            estourou = (limites.get(req) is not None and n + 1 > limites[req]) or \
                       (limites.get(tok) is not None and t + tokens > limites[tok])
            if estourou and primeiro is not None:
                quando = max(quando, primeiro + seg)
        return quando

    def tem_folga(self, vaga: str, limites: dict, tokens: int) -> bool:
        return self.espera_ate(vaga, limites, tokens) == 0

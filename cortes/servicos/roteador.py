"""Roteador: em que ORDEM tentar as vagas. Não fala com a rede.

Regras, em ordem: (1) fortes antes dos fracos; (2) prioridade do provedor (ordem do config/catálogo);
(3) dentro da mesma prioridade, quem acertou mais e respondeu mais rápido nas últimas chamadas.
`ordenar` é estável: sem histórico, a ordem original é mantida.
"""
import statistics
import time

LENTO_MS = 20_000
JANELA = 20


def cabe(vaga: dict, tokens: int) -> bool:
    """O pedido cabe na janela de contexto do modelo? (contexto desconhecido = cabe)"""
    return vaga.get("contexto") is None or tokens <= vaga["contexto"]


class Desempenho:
    """Guarda o resultado das últimas chamadas de cada vaga (tabela ia_resultado)."""

    def __init__(self, db, agora=time.time):
        self.db, self.agora = db, agora

    def registrar(self, vaga: str, ok: bool, ms: int) -> None:
        agora = self.agora()
        self.db.x("DELETE FROM ia_resultado WHERE ts < ?", agora - 7 * 86400)
        self.db.x("INSERT INTO ia_resultado(vaga, ts, ok, ms) VALUES(?,?,?,?)", vaga, agora, 1 if ok else 0, int(ms))

    def pontuacao(self, vaga: str) -> float:
        """0..1: taxa de acerto das últimas 20 chamadas, menos 0,1 se a mediana de tempo passar de 20 s."""
        rows = self.db.q("SELECT ok, ms FROM ia_resultado WHERE vaga=? ORDER BY rowid DESC LIMIT ?", vaga, JANELA)
        if not rows:
            return 0.5
        taxa = sum(r["ok"] for r in rows) / len(rows)
        if statistics.median(r["ms"] for r in rows) > LENTO_MS:
            taxa -= 0.1
        return max(0.0, taxa)


def ordenar(vagas: list, desempenho: Desempenho) -> list:
    return sorted(vagas, key=lambda v: (not v.get("forte"), v.get("prioridade", 0),
                                        -desempenho.pontuacao(f"{v['prov']}:{v['modelo']}")))

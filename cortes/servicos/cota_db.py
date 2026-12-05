"""Guarda no banco o estado de cada "vaga" do rodízio (provedor:modelo): até quando está pausada e
quanto foi usada hoje. Assim uma pausa de cota diária sobrevive a um reinício do agente.
Nunca guarda a chave — só o nome do provedor."""
import datetime as dt


class CotaDB:
    def __init__(self, db, hoje=lambda: dt.date.today().isoformat()):
        self.db = db
        self.hoje = hoje

    def _garantir(self, vaga, prov=None, modelo=None):
        if prov is None and ":" in vaga:
            prov, modelo = vaga.split(":", 1)
        self.db.x("INSERT OR IGNORE INTO ia_cota(vaga, prov, modelo, dia) VALUES(?,?,?,?)",
                  vaga, prov, modelo, self.hoje())

    def pausa_ate(self, vaga) -> float:
        r = self.db.q("SELECT pausa_ate FROM ia_cota WHERE vaga=?", vaga)
        return float(r[0]["pausa_ate"] or 0) if r else 0

    def pausar(self, vaga, ate, motivo):
        self._garantir(vaga)
        self.db.x("UPDATE ia_cota SET pausa_ate=?, motivo=? WHERE vaga=?", float(ate), motivo, vaga)

    def registrar_uso(self, vaga, prov, modelo, tokens):
        self._garantir(vaga, prov, modelo)
        hoje = self.hoje()
        self.db.x("""UPDATE ia_cota SET
                       usos_dia = CASE WHEN dia=? THEN usos_dia ELSE 0 END + 1,
                       tokens_dia = CASE WHEN dia=? THEN tokens_dia ELSE 0 END + ?,
                       dia=?, erros_400=0 WHERE vaga=?""", hoje, hoje, int(tokens or 0), hoje, vaga)

    def registrar_400(self, vaga) -> int:
        self._garantir(vaga)
        self.db.x("UPDATE ia_cota SET erros_400 = erros_400 + 1 WHERE vaga=?", vaga)
        return self.db.q("SELECT erros_400 FROM ia_cota WHERE vaga=?", vaga)[0]["erros_400"]

    def resumo(self):
        return [dict(r) for r in self.db.q(
            "SELECT vaga, prov, modelo, pausa_ate, motivo, usos_dia, tokens_dia FROM ia_cota ORDER BY vaga")]

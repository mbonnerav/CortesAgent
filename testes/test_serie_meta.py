import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.serie import chamada, motivo_meta  # noqa: E402

CFG = {"serie": {"VIEWS_PARTE2": 250, "CURTIDAS_PARTE2": 10}}


def test_chamada_promete_curtidas():
    assert chamada(CFG, 2) == "❤️ Bateu 10 curtidas, sai a PARTE 2!"


def test_chamada_parte_3():
    assert chamada(CFG, 3) == "❤️ Bateu 10 curtidas, sai a PARTE 3!"


def test_meta_por_curtidas():
    assert motivo_meta(CFG, views=120, likes=11) == "11 curtidas (meta 10)"


def test_meta_por_views_continua_valendo():
    assert motivo_meta(CFG, views=300, likes=2) == "300 views (meta 250)"


def test_sem_meta():
    assert motivo_meta(CFG, views=100, likes=3) is None
    assert motivo_meta(CFG, views=None, likes=None) is None


def test_padrao_10_curtidas():
    assert chamada({"serie": {}}, 2).startswith("❤️ Bateu 10 curtidas")


def test_texto_dentro_do_video_fala_de_curtidas():
    from cortes.serie import cta_video
    assert cta_video(CFG, 2) == "10 CURTIDAS = PARTE 2"


def test_gerar_partes_ate_a_3(monkeypatch):
    from cortes import serie
    chamadas = []
    linhas = {58: {"corte_id": 58, "parte": 1}}

    def reg(cdb, db, c, cfg):
        return linhas[c["id"]]

    def prox(db, cdb, cfg, ia, r, pastas, motivo):
        novo = 100 + r["parte"]
        linhas[novo] = {"corte_id": novo, "parte": r["parte"] + 1}
        chamadas.append(r["parte"] + 1)
        return {"corte_id": novo, "parte": r["parte"] + 1, "titulo": f"P{r['parte'] + 1}"}

    class DBFalso:
        def q(self, sql, i):
            return [{"id": i}]
    monkeypatch.setattr(serie, "registrar", reg)
    monkeypatch.setattr(serie, "gerar_proxima", prox)
    out = serie.gerar_partes(DBFalso(), None, CFG, None, {}, 58, ate=3)
    assert chamadas == [2, 3] and [o["parte"] for o in out] == [2, 3]


def test_gerar_partes_para_se_uma_falhar(monkeypatch):
    from cortes import serie
    monkeypatch.setattr(serie, "registrar", lambda cdb, db, c, cfg: {"corte_id": c["id"], "parte": 1})
    monkeypatch.setattr(serie, "gerar_proxima", lambda *a: None)

    class DBFalso:
        def q(self, sql, i):
            return [{"id": i}]
    assert serie.gerar_partes(DBFalso(), None, CFG, None, {}, 58, ate=3) == []

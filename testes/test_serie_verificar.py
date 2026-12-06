"""Verificação automática das partes, com banco de verdade (as linhas do SQLite não têm .get)."""
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from cortes import serie  # noqa: E402
from cortes.db import DB  # noqa: E402

CFG = {"serie": {"CURTIDAS_PARTE2": 10, "VIEWS_PARTE2": 250}, "tiktok": {"usuario": "canal"}}


@pytest.mark.parametrize("likes,views,gera", [(12, 50, True), (1, 300, True), (1, 50, False)])
def test_verificar_le_curtidas_do_banco(tmp_path, monkeypatch, likes, views, gera):
    db, cdb = DB(tmp_path / "agente.db"), serie.CortesDB(tmp_path / "cortes.db")
    cid = db.x("INSERT INTO cortes(titulo,likes,views,tiktok_id,status) VALUES('t',?,?,'1','postado')", likes, views)
    cdb.x("""INSERT INTO cortes(corte_id,id_serie,parte,data_post,dur_fonte,fim_seg,views,titulo)
             VALUES(?,'s',1,?,600,100,?,'t')""", cid, time.time(), views)
    pedidas = []
    monkeypatch.setattr(serie, "gerar_proxima", lambda *a: pedidas.append(a) or {"parte": 2})
    serie.verificar(db, cdb, CFG, None, {}, ler_comentarios=False)
    assert bool(pedidas) == gera

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ferramentas.corrigir_caminhos import corrigir  # noqa: E402

ANTIGO = r"D:\CortesAgent-20261130T204840Z-1-001\CortesAgent"
NOVO = r"D:\CortesAgent"


def _banco(tmp_path, arquivos):
    db = tmp_path / "agente.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE cortes (id INTEGER PRIMARY KEY, arquivo TEXT)")
    con.executemany("INSERT INTO cortes(arquivo) VALUES (?)", [(a,) for a in arquivos])
    con.commit()
    con.close()
    return db


def _arquivos(db):
    con = sqlite3.connect(db)
    r = [a for (a,) in con.execute("SELECT arquivo FROM cortes ORDER BY id")]
    con.close()
    return r


def test_troca_prefixo(tmp_path):
    db = _banco(tmp_path, [ANTIGO + r"\prontos\a.mp4"])
    assert corrigir(db, ANTIGO, NOVO) == 1
    assert _arquivos(db) == [NOVO + r"\prontos\a.mp4"]


def test_ignora_null_e_outros(tmp_path):
    db = _banco(tmp_path, [None, r"C:\Outro\x.mp4"])
    assert corrigir(db, ANTIGO, NOVO) == 0
    assert _arquivos(db) == [None, r"C:\Outro\x.mp4"]


def test_maiusculas_diferentes(tmp_path):
    db = _banco(tmp_path, [ANTIGO.lower() + r"\prontos\b.mp4"])
    assert corrigir(db, ANTIGO, NOVO) == 1
    assert _arquivos(db) == [NOVO + r"\prontos\b.mp4"]


def test_nao_troca_pasta_com_mesmo_comeco(tmp_path):
    db = _banco(tmp_path, [ANTIGO + r"2\prontos\c.mp4"])
    assert corrigir(db, ANTIGO, NOVO) == 0

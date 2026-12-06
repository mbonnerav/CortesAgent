import sqlite3, time, json
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS temas(
  id INTEGER PRIMARY KEY, nome TEXT UNIQUE, tipo TEXT, pai TEXT,
  ativo INTEGER DEFAULT 1, criado REAL, motivo_inativo TEXT);
CREATE TABLE IF NOT EXISTS fontes(
  id TEXT PRIMARY KEY, url TEXT, titulo TEXT, canal TEXT, tema TEXT,
  status TEXT, criado REAL, erro TEXT);
CREATE TABLE IF NOT EXISTS cortes(
  id INTEGER PRIMARY KEY, fonte TEXT, tema TEXT, arquivo TEXT, titulo TEXT,
  legenda TEXT, inicio REAL, fim REAL, nota REAL, status TEXT,
  criado REAL, postado REAL, tiktok_id TEXT, views INTEGER, likes INTEGER,
  medido REAL, erro TEXT);
CREATE TABLE IF NOT EXISTS estado(chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS ia_modelos(
  prov TEXT, modelo TEXT, contexto INTEGER, visto REAL, PRIMARY KEY(prov, modelo));
CREATE TABLE IF NOT EXISTS ia_uso(vaga TEXT, ts REAL, tokens INTEGER);
CREATE INDEX IF NOT EXISTS ia_uso_vaga_ts ON ia_uso(vaga, ts);
CREATE TABLE IF NOT EXISTS ia_resultado(vaga TEXT, ts REAL, ok INTEGER, ms INTEGER);
CREATE INDEX IF NOT EXISTS ia_resultado_vaga_ts ON ia_resultado(vaga, ts);
CREATE TABLE IF NOT EXISTS ia_cota(
  vaga TEXT PRIMARY KEY, prov TEXT, modelo TEXT, pausa_ate REAL DEFAULT 0, motivo TEXT,
  erros_400 INTEGER DEFAULT 0, usos_dia INTEGER DEFAULT 0, tokens_dia INTEGER DEFAULT 0, dia TEXT);
"""


class DB:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(SCHEMA)
        for col in ("serie TEXT", "parte INTEGER", "total INTEGER", "revisao TEXT", "dur_fonte REAL", "ia_modelos TEXT",
                    "tentativas INTEGER DEFAULT 0"):
            try:
                self.c.execute(f"ALTER TABLE cortes ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        self.c.commit()

    def q(self, sql, *a):
        return self.c.execute(sql, a).fetchall()

    def x(self, sql, *a):
        cur = self.c.execute(sql, a)
        self.c.commit()
        return cur.lastrowid

    # ---- estado (timestamps de tarefas periódicas) ----
    def get(self, k, padrao=None):
        r = self.q("SELECT valor FROM estado WHERE chave=?", k)
        return json.loads(r[0]["valor"]) if r else padrao

    def set(self, k, v):
        self.x("INSERT OR REPLACE INTO estado VALUES(?,?)", k, json.dumps(v))

    # ---- temas ----
    def add_tema(self, nome, tipo, pai=None):
        nome = nome.strip()
        if not nome:
            return
        self.x("INSERT OR IGNORE INTO temas(nome,tipo,pai,criado) VALUES(?,?,?,?)",
               nome, tipo, pai, time.time())

    def temas_ativos(self):
        return self.q("SELECT * FROM temas WHERE ativo=1")

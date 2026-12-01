"""Troca o começo dos caminhos de arquivo gravados no banco quando a pasta do agente muda de lugar.

Uso: python ferramentas\\corrigir_caminhos.py <banco.db> <pasta_antiga> <pasta_nova>
(A partir da fase 2 os caminhos passam a ser relativos e este script deixa de ser necessário.)
"""
import sqlite3
import sys
from pathlib import Path


def corrigir(db_path, antigo: str, novo: str) -> int:
    antigo = antigo.rstrip("\\/") + "\\"
    novo = novo.rstrip("\\/") + "\\"
    con = sqlite3.connect(db_path)
    try:
        cur = con.execute(
            "UPDATE cortes SET arquivo = ? || substr(arquivo, ?) "
            "WHERE arquivo IS NOT NULL AND lower(substr(arquivo, 1, ?)) = lower(?)",
            (novo, len(antigo) + 1, len(antigo), antigo))
        con.commit()
        return cur.rowcount
    finally:
        con.close()


if __name__ == "__main__":
    db, ant, nov = sys.argv[1:4]
    n = corrigir(Path(db), ant, nov)
    print(f"caminhos corrigidos: {n}")

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.legenda import montar_descricao  # noqa: E402


def test_tira_hashtag_repetida_sem_diferenciar_maiusculas():
    d = montar_descricao("Texto", "#GTA6 #EasterEgg #gta6", "#GTA6 #GTAVI #cortes", "Gui Costa")
    assert d == "Texto\n\n#GTA6 #EasterEgg #GTAVI #cortes\n📺 Crédito: Gui Costa"


def test_sem_canal_e_sem_hashtags_da_ia():
    assert montar_descricao("Texto", "", "#GTA6", None) == "Texto\n\n#GTA6"


def test_hashtag_sem_cerquilha_vira_hashtag():
    assert montar_descricao("T", "GTA6 bug", "", "") == "T\n\n#GTA6 #bug"

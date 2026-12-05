import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.temas import fonte_combina, hashtags_do_tema, nicho_de, no_foco, sortear_nicho  # noqa: E402

MIST = ["mistério", "misterio", "lenda", "assombr", "paranormal", "sobrenatural", "inexplic", "desaparec",
        "fantasma", "ovni", "enigma", "ritual", "amaldiço", "satân", "satan"]
CFG = {"tiktok": {"hashtags_fixas": "#cortes"},
       "agente": {"nichos": [
           {"nome": "GTA 6", "peso": 0.7, "grupos": [["gta"], ["bug", "mistério", "lenda", "teoria"]],
            "fonte_precisa": ["gta"], "hashtags": "#GTA6 #GTAVI #cortes"},
           {"nome": "Mistérios reais", "peso": 0.3, "grupos": [MIST],
            "excluir": ["gta", "jogo", "game", "minecraft", "roblox"], "fonte_precisa": MIST,
            "hashtags": "#misterio #lendasurbanas #cortes"}]}}


def test_tema_de_gta_vai_para_gta():
    assert nicho_de(CFG, "GTA 6 lendas urbanas")["nome"] == "GTA 6"


def test_tema_de_misterio_real():
    assert nicho_de(CFG, "lendas urbanas brasileiras")["nome"] == "Mistérios reais"


def test_misterio_de_jogo_nao_e_misterio_real():
    assert nicho_de(CFG, "mistérios do minecraft") is None


def test_fora_de_todos_os_nichos():
    assert nicho_de(CFG, "Flow Podcast") is None and not no_foco(CFG, "Flow Podcast")


def test_legado_foco_unico_continua_funcionando():
    cfg = {"agente": {"foco": [["gta"], ["bug"]]}}
    assert no_foco(cfg, "GTA 6 bug") and not no_foco(cfg, "GTA 6 trailer")


def test_sem_nicho_e_sem_foco_aceita_tudo():
    assert no_foco({"agente": {}}, "qualquer coisa")


def test_fonte_irl_recusada_em_tema_de_gta():
    ok, motivo = fonte_combina(CFG, "GTA 6 lendas urbanas", "FUI NA CASA SATANICA E DEU RUIM - CAÇADORES DE LENDAS")
    assert not ok and "GTA 6" in motivo


def test_fonte_de_gta_aceita_em_tema_de_gta():
    assert fonte_combina(CFG, "GTA 6 teorias", "A MAIOR TEORIA do GTA VI explicada")[0]


def test_fonte_de_jogo_recusada_em_misterio_real():
    assert not fonte_combina(CFG, "lendas urbanas brasileiras", "LENDA do GTA 6 que ninguém sabe")[0]


def test_fonte_irl_aceita_em_misterio_real():
    assert fonte_combina(CFG, "casas assombradas investigação", "FUI NA CASA SATANICA E DEU RUIM - CAÇADORES DE LENDAS")[0]


def test_sortear_respeita_peso():
    assert sortear_nicho(CFG, {"GTA 6", "Mistérios reais"}, rnd=lambda: 0.69) == "GTA 6"
    assert sortear_nicho(CFG, {"GTA 6", "Mistérios reais"}, rnd=lambda: 0.71) == "Mistérios reais"


def test_sortear_so_entre_disponiveis():
    assert sortear_nicho(CFG, {"Mistérios reais"}, rnd=lambda: 0.1) == "Mistérios reais"
    assert sortear_nicho(CFG, set(), rnd=lambda: 0.1) is None


def test_hashtags_por_nicho():
    assert hashtags_do_tema(CFG, "lendas urbanas brasileiras") == "#misterio #lendasurbanas #cortes"
    assert hashtags_do_tema(CFG, "GTA 6 teorias") == "#GTA6 #GTAVI #cortes"
    assert hashtags_do_tema(CFG, "Flow Podcast") == "#cortes"

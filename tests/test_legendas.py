"""Testa a montagem da legenda por rede e a trava de conferência antes de publicar.
Consome legendas.py; não usa rede.
"""
import pytest

from legendas import LIMITE_LEGENDA, conferir, montar


def test_tiktok_e_instagram_levam_fonte_e_ate_cinco_hashtags():
    l = montar("Texto.", ["a", "b", "c", "d", "e", "f"], ["https://v/1"], None)
    assert "https://v/1" in l["tiktok"] and l["instagram"].count("#") == 5


def test_facebook_leva_no_maximo_duas_hashtags_e_o_link_do_artigo():
    l = montar("Texto. Link na bio.", ["a", "b", "c", "d"], ["https://v/1"], "https://mff/artigo/")
    assert l["facebook"].count("#") == 2
    assert "https://mff/artigo/" in l["facebook"] and "Link na bio" not in l["facebook"]


def test_nenhuma_legenda_passa_de_2200():
    assert all(len(t) <= 2200 for t in montar("x" * 5000, ["a"], ["https://v/1"], None).values())


def test_layout_corpo_fontes_e_hashtags_separados_por_linha_em_branco():
    l = montar("Texto.", ["a", "b"], ["https://v/1", "https://v/2"], None)
    assert l["tiktok"] == "Texto.\n\nFonte: https://v/1\nFonte: https://v/2\n\n#a #b"


def test_facebook_poe_leia_o_artigo_antes_das_fontes():
    l = montar("Texto.", ["a"], ["https://v/1"], "https://mff/artigo/")
    assert l["facebook"] == "Texto.\n\nLeia o artigo: https://mff/artigo/\nFonte: https://v/1\n\n#a"


def test_link_na_bio_some_so_no_facebook_sem_diferenciar_maiusculas():
    l = montar("Texto. LINK NA BIO", ["a"], ["https://v/1"], "https://mff/artigo/")
    assert l["facebook"].startswith("Texto.\n\n")
    assert "bio" not in l["facebook"].lower()


def test_tiktok_e_instagram_mantem_corpo_e_ignoram_artigo_url():
    l = montar("Texto. Link na bio.", ["a"], ["https://v/1"], "https://mff/artigo/")
    for rede in ("tiktok", "instagram"):
        assert l[rede].startswith("Texto. Link na bio.\n\n")
        assert "mff/artigo" not in l[rede]


def test_corte_no_corpo_em_limite_de_palavra_com_reticencias_e_rodape_intacto():
    fonte = "https://v/1"
    l = montar("palavra " * 600, ["a", "b"], [fonte], None)["tiktok"]
    corpo, rodape = l.split("\n\n", 1)
    assert len(l) <= LIMITE_LEGENDA and corpo.endswith("palavra…")
    assert rodape == f"Fonte: {fonte}\n\n#a #b"


def test_rodape_sozinho_acima_do_limite_levanta_erro():
    with pytest.raises(ValueError):
        montar("Texto.", ["a"], ["https://v/" + "x" * LIMITE_LEGENDA], None)


def test_sem_linhas_em_branco_nas_pontas_nem_duplicadas():
    for texto in montar("  Texto.\n\n", ["a"], ["https://v/1"], None).values():
        assert texto == texto.strip() and "\n\n\n" not in texto


def test_conferir_aprova_legendas_montadas():
    fontes = ["https://v/1"]
    assert conferir(montar("Texto.", ["a"], fontes, None), fontes) == []


def test_conferir_reprova_legenda_acima_do_limite():
    legendas = montar("Texto.", [], ["https://v/1"], None)
    legendas["tiktok"] = "x" * (LIMITE_LEGENDA + 1) + " https://v/1"
    motivos = conferir(legendas, ["https://v/1"])
    assert len(motivos) == 1 and "tiktok" in motivos[0] and "limite" in motivos[0]


def test_conferir_reprova_legenda_sem_alguma_fonte():
    legendas = montar("Texto.", [], ["https://v/1", "https://v/2"], None)
    legendas["instagram"] = "Texto https://v/1"
    motivos = conferir(legendas, ["https://v/1", "https://v/2"])
    assert len(motivos) == 1 and "instagram" in motivos[0] and "https://v/2" in motivos[0]


def test_link_na_bio_no_meio_da_frase_remove_a_frase_inteira_no_facebook():
    l = montar("Veja. Siga o link na bio para ver mais. Fim.", ["a"], ["https://v/1"], "https://mff/a/")
    assert l["facebook"].startswith("Veja. Fim.\n\n")


def test_link_na_biografia_nao_e_removido():
    l = montar("Leia o link na biografia dele.", ["a"], ["https://v/1"], "https://mff/a/")
    assert l["facebook"].startswith("Leia o link na biografia dele.\n\n")


def test_hashtag_vazia_e_descartada_e_cerquilha_nao_duplica():
    l = montar("Texto.", ["", "#a", " ", "b"], ["https://v/1"], None)
    assert l["tiktok"].endswith("\n\n#a #b") and "##" not in l["tiktok"]


def test_conferir_reprova_quando_falta_uma_rede():
    legendas = montar("Texto.", ["a"], ["https://v/1"], None)
    del legendas["facebook"]
    motivos = conferir(legendas, ["https://v/1"])
    assert len(motivos) == 1 and "facebook" in motivos[0]


def test_sem_espaco_para_o_corpo_levanta_erro():
    url = "https://v/" + "x" * (LIMITE_LEGENDA - 1 - 2 - 7 - len("https://v/"))
    with pytest.raises(ValueError):
        montar("Texto longo demais.", [], [url], None)


def test_leia_o_artigo_sobrevive_ao_corte_no_facebook():
    l = montar("palavra " * 600, ["a"], ["https://v/1"], "https://mff/a/")["facebook"]
    assert "Leia o artigo: https://mff/a/\nFonte: https://v/1\n\n#a" in l and len(l) <= LIMITE_LEGENDA


def test_conferir_reprova_veiculo_no_corpo_mas_nao_na_linha_de_fonte():
    fontes = ["https://olhardigital.com.br/x"]
    limpa = montar("Texto sem veículo.", ["a"], fontes, None)
    assert conferir(limpa, fontes, ["Olhar Digital"]) == []
    suja = montar("Veja no Olhar Digital. Fonte: Olhar Digital.", ["a"], fontes, None)
    motivos = conferir(suja, fontes, ["Olhar Digital"])
    assert len(motivos) == 3 and all("no corpo" in m for m in motivos)


def test_conferir_nao_confunde_veiculo_curto_com_trecho_de_outra_palavra():
    fontes = ["https://g1.globo.com/x"]
    assert conferir(montar("Dado de G10 e AG1X.", ["a"], fontes, None), fontes, ["G1"]) == []

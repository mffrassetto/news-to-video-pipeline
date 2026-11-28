"""Testa o artigo de domingo como o blog o recebe: a seção de fontes do código, o HTML e a validação única.
Consome artigo_do_blog.py e publicadores.WordPress com HTTP falso; sem rede.
"""
import pytest

import artigo_do_blog as artigo
from modelos import Resumo
from publicadores import WordPress

ITENS = [("Veículo A", "Primeira"), ("Mercado & Consumo", "Segunda")]
FONTES = ["https://a.exemplo/2026/11/loja-lanca-busca", "https://www.mercadoeconsumo.com.br/noticia/123?x=1&y=2"]


@pytest.mark.parametrize("url,esperado", [
    ("https://a.exemplo/2026/11/loja-lanca-busca?utm=1", "https://a.exemplo/2026/11/loja-lanca-busca?utm=1"),
    # Com "&" a URL vira o endereço do veículo, sempre: cortar a query apontava para a página errada.
    ("https://a.exemplo/2026/11/loja-lanca-busca?utm=1&b=2#topo", "https://a.exemplo/"),
    ("https://a.exemplo/noticia/12345?a=1&b=2", "https://a.exemplo/"),
    ("https://a.exemplo/ultimas-noticias/?id=1&x=2", "https://a.exemplo/"),
    ("https://a.exemplo/index.php?id=5&c=2", "https://a.exemplo/"),
    ("https://a.exemplo/a&b/loja-lanca-busca", "https://a.exemplo/"),
    ("https://a.exemplo/a (b)", "https://a.exemplo/a%20%28b%29"),
    ('https://a.exemplo/x?q="a"<b>', "https://a.exemplo/x?q=%22a%22%3Cb%3E"),
])
def test_endereco_da_fonte_sem_e_comercial(url, esperado):
    assert artigo.endereco_da_fonte(url) == esperado and "&" not in esperado


def test_aspas_e_sinais_na_url_sao_codificados_e_nunca_voltam_como_motivo_ao_modelo():
    fontes = ['https://a.exemplo/x?q="a"<b>', "https://a.exemplo/y?z=>1"]
    resumo = Resumo("Capa", [("A", "Primeira"), ("B", "Segunda")], "Legenda.", [], fontes, "T", "D", "Introdução.")
    completo = artigo.artigo_completo(resumo)
    assert artigo.motivos_do_artigo("T", "D", completo) == []
    assert not any(c in completo.split("## Fontes")[1] for c in '"<>')


def test_secao_de_fontes_traz_veiculo_e_link_de_cada_item_na_ordem():
    secao = artigo.secao_de_fontes(ITENS, FONTES)
    assert secao.splitlines() == ["## Fontes", "", f"- [Veículo A]({FONTES[0]})",
                                  "- [mercadoeconsumo.com.br](https://www.mercadoeconsumo.com.br/)"]


def test_artigo_completo_termina_na_secao_de_fontes_e_o_blog_aceita():
    resumo = Resumo("Capa", ITENS, "Legenda.", [], FONTES, "T", "D", "Introdução.\n\n## Primeira\n\nTexto.\n")
    completo = artigo.artigo_completo(resumo)
    assert completo.endswith(artigo.secao_de_fontes(ITENS, FONTES)) and completo.startswith("Introdução.")
    assert artigo.motivos_do_artigo("T", "D", completo) == []
    assert '<a href="https://www.mercadoeconsumo.com.br/">' in artigo.html_do_artigo(completo)


@pytest.mark.parametrize("corpo,simbolo,trecho", [
    ("Vá em Configurações > Privacidade e revise.", ">", "ções > Privacidade"),
    ("Lojas com menos de 3 < 5 funcionários.", "<", "3 < 5"),
    ("A editora L&PM lançou uma coleção.", "&", "L&PM"),
])
def test_motivo_diz_o_simbolo_e_mostra_o_trecho(corpo, simbolo, trecho):
    motivos = artigo.motivos_do_artigo("T", "D", corpo)
    assert len(motivos) == 1 and f"caractere {simbolo}" in motivos[0] and trecho in motivos[0]


def test_citacao_de_markdown_no_comeco_da_linha_nao_e_recusada():
    assert artigo.motivos_do_artigo("T", "D", "> Uma citação.\n\nTexto.") == []


@pytest.mark.parametrize("titulo,descricao", [("A & B", "D"), ("T", "D & E")])
def test_e_comercial_no_titulo_e_na_descricao_tambem_volta_como_motivo(titulo, descricao):
    assert any("caractere &" in m for m in artigo.motivos_do_artigo(titulo, descricao, "Texto."))


class SemRede:
    def __getattr__(self, nome):
        raise AssertionError("o publicador não podia chamar a rede")


@pytest.mark.parametrize("corpo", ["Vá em Configurações > Privacidade.", "Menos de 3 < 5.", "L&PM lança coleção."])
def test_publicador_recusa_com_os_mesmos_motivos_da_trava(tmp_path, corpo):
    capa = tmp_path / "capa.png"
    capa.write_bytes(b"png")
    with pytest.raises(ValueError) as erro:
        WordPress("https://site.exemplo", "u", "s", 9, http=SemRede()).publicar("T", "D", corpo, capa, "slug")
    assert str(erro.value) == "; ".join(artigo.motivos_do_artigo("T", "D", corpo))


@pytest.mark.parametrize("url,esperado", [
    ("https://usuario:senha@a.exemplo/2026/11/loja", "https://a.exemplo/2026/11/loja"),
    ("https://usuario:senha@a.exemplo:8443/x?a=1&b=2", "https://a.exemplo:8443/"),
    ("https://a.exemplo:porta/x", None),
    ("https://[::1/x", None),
    ("sem-endereco", None),
])
def test_endereco_da_fonte_sem_credencial_e_sem_url_malformada(url, esperado):
    assert artigo.endereco_da_fonte(url) == esperado


def test_fonte_sem_endereco_sai_so_com_o_nome_do_veiculo_e_o_artigo_e_aceito():
    secao = artigo.secao_de_fontes([("Veículo A", "T"), ("B & C", "U")], ["https://a.exemplo:porta/x", "https://[::1/x"])
    assert secao.splitlines()[2:] == ["- Veículo A", "- fonte"]
    assert artigo.motivos_do_artigo("T", "D", "Texto.\n\n" + secao) == []
    assert "usuario" not in artigo.secao_de_fontes([("A", "T")], ["https://usuario:senha@a.exemplo/x"])

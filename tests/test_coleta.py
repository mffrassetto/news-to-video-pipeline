"""Testa leitura de RSS/Atom, filtro de idade e duplicidade, e extração de texto.
Nenhum teste usa rede: o download é sempre injetado.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

import coleta
import config
from config import HORAS_MAX_NOTICIA
from fontes import Fonte
from registro import abrir

DADOS = Path(__file__).parent / "dados"
RSS = (DADOS / "rss_valido.xml").read_bytes()
ATOM = (DADOS / "atom_valido.xml").read_bytes()
QUEBRADO = (DADOS / "rss_quebrado.xml").read_bytes()
FONTE = Fonte("Veículo", "ia", "https://v/feed")
AGORA = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)


def feed_com_itens(itens: list[tuple[str, datetime]]) -> bytes:
    corpo = "".join(
        f"<item><title>T {url}</title><link>{url}</link><description>r</description>"
        f"<pubDate>{quando.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate></item>"
        for url, quando in itens
    )
    return f'<?xml version="1.0"?><rss version="2.0"><channel>{corpo}</channel></rss>'.encode()


def test_le_rss_e_atom():
    assert len(coleta.ler_feed(RSS, FONTE)) == 3 and len(coleta.ler_feed(ATOM, FONTE)) == 2


def test_campos_da_noticia_e_data_sem_fuso_em_utc():
    terceira = coleta.ler_feed(RSS, FONTE)[2]
    assert (terceira.url, terceira.titulo, terceira.resumo) == (
        "https://v/terceira", "Terceira sem fuso", "Resumo da terceira.")
    assert (terceira.veiculo, terceira.tema) == ("Veículo", "ia")
    assert terceira.publicada_em == datetime(2026, 11, 20, 8, 0, tzinfo=timezone.utc)


def test_atom_usa_link_content_e_updated_quando_faltam_os_outros():
    segunda = coleta.ler_feed(ATOM, FONTE)[1]
    assert segunda.url == "https://v/atom-dois"
    assert segunda.resumo == "Conteúdo dois."
    assert segunda.publicada_em == datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)


def test_feed_quebrado_devolve_lista_vazia_sem_excecao():
    assert coleta.ler_feed(QUEBRADO, FONTE) == []


def test_descarta_mais_de_o_limite_de_horas_e_ja_publicada(tmp_path):
    registro = abrir(tmp_path / "r.db")
    registro.gravar_dia(AGORA.date(), estado="PUBLICADO", url="https://v/ja-publicada")
    xml = feed_com_itens([
        ("https://v/velha", AGORA - timedelta(hours=HORAS_MAX_NOTICIA + 1)),
        ("https://v/ja-publicada", AGORA - timedelta(hours=2)),
        ("https://v/valida", AGORA - timedelta(hours=3)),
    ])
    resultado = coleta.candidatas("ia", AGORA, registro, lambda url: xml)
    assert {n.url for n in resultado} == {"https://v/valida"}


def test_mesma_url_em_dois_feeds_aparece_uma_vez(tmp_path):
    xml = feed_com_itens([("https://v/repetida", AGORA - timedelta(hours=1))])
    resultado = coleta.candidatas("ia", AGORA, abrir(tmp_path / "r.db"), lambda url: xml)
    assert [n.url for n in resultado] == ["https://v/repetida"]


def test_item_com_data_no_futuro_e_descartado(tmp_path):
    xml = feed_com_itens([
        ("https://v/futura", AGORA + timedelta(hours=5)),
        ("https://v/agora", AGORA - timedelta(hours=1)),
    ])
    resultado = coleta.candidatas("ia", AGORA, abrir(tmp_path / "r.db"), lambda url: xml)
    assert [n.url for n in resultado] == ["https://v/agora"]


def test_ordena_da_mais_recente_para_a_mais_antiga(tmp_path):
    xml = feed_com_itens([
        ("https://v/antiga", AGORA - timedelta(hours=10)),
        ("https://v/nova", AGORA - timedelta(hours=1)),
        ("https://v/meio", AGORA - timedelta(hours=5)),
    ])
    primeira_url = coleta.fontes_do_tema("ia")[0].rss
    resultado = coleta.candidatas(
        "ia", AGORA, abrir(tmp_path / "r.db"),
        lambda url: xml if url == primeira_url else b"")
    assert [n.url for n in resultado] == ["https://v/nova", "https://v/meio", "https://v/antiga"]


def test_um_veiculo_fora_do_ar_nao_derruba_os_outros(tmp_path, caplog):
    primeira_url = coleta.fontes_do_tema("ia")[0].rss
    xml = feed_com_itens([("https://v/ok", AGORA - timedelta(hours=1))])

    def baixar_instavel(url: str) -> bytes:
        if url == primeira_url:
            raise ConnectionError("fora do ar")
        return xml

    with caplog.at_level("WARNING"):
        resultado = coleta.candidatas("ia", AGORA, abrir(tmp_path / "r.db"), baixar_instavel)
    assert len(resultado) >= 1
    assert coleta.fontes_do_tema("ia")[0].veiculo in caplog.text


def test_feed_que_nao_e_xml_e_ignorado_com_aviso(tmp_path, caplog):
    with caplog.at_level("WARNING"):
        resultado = coleta.candidatas("ia", AGORA, abrir(tmp_path / "r.db"), lambda url: QUEBRADO)
    assert resultado == []
    assert "OpenAI" in caplog.text


def test_so_le_fontes_do_tema_pedido(tmp_path):
    pedidas: list[str] = []
    coleta.candidatas("sites", AGORA, abrir(tmp_path / "r.db"),
                      lambda url: pedidas.append(url) or RSS)
    assert pedidas == [f.rss for f in coleta.fontes_do_tema("sites")]


def test_extrai_texto_da_materia_de_html_pequeno():
    html = ("<html><body><nav>menu</nav><article><h1>Título</h1>"
            + "<p>Frase longa o bastante para ser considerada conteúdo principal da matéria. " * 6
            + "</p></article></body></html>")
    assert "conteúdo principal da matéria" in coleta.extrair_texto(html)


def test_baixar_texto_usa_o_downloader_injetado():
    html = "<html><body><article><p>" + "Texto da matéria inteira com bastante conteúdo. " * 10 + "</p></article></body></html>"
    assert "Texto da matéria" in coleta.baixar_texto(
        "https://v/x", baixar=lambda url: html.encode())


def test_baixar_texto_respeita_pagina_em_iso_8859_1():
    html = ('<html><head><meta charset="iso-8859-1"></head><body><article><p>'
            + "Informação sobre automação e comunicação no comércio eletrônico. " * 10
            + "</p></article></body></html>")
    texto = coleta.baixar_texto("https://v/x", baixar=lambda url: html.encode("iso-8859-1"))
    assert "Informação sobre automação" in texto and "\ufffd" not in texto


def test_titulo_perde_o_credito_de_autor_do_feed():
    titulo = "Example Search Announces December 2026 Ranking Update Ahead Of Rollout via @sejournal, @MattGSouthern"
    xml = feed_com_itens([("https://v/a", AGORA)]).replace(b"T https://v/a", titulo.encode())
    assert coleta.ler_feed(xml, FONTE)[0].titulo == "Example Search Announces December 2026 Ranking Update Ahead Of Rollout"


@pytest.mark.parametrize("titulo", ["Plugin lançado via @wordpress na semana", "O que é o Via Varejo"])
def test_titulo_sem_credito_no_fim_fica_como_esta(titulo):
    xml = feed_com_itens([("https://v/a", AGORA)]).replace(b"T https://v/a", titulo.encode())
    assert coleta.ler_feed(xml, FONTE)[0].titulo == titulo


def test_fontes_sao_americanas_cada_tema_tem_ao_menos_cinco_e_nenhuma_foi_vetada():
    from fontes import FONTES
    for tema in ("ia", "sites", "ecommerce", "tecnologia"):
        assert len([f for f in FONTES if f.tema == tema]) >= 5
    assert not [f for f in FONTES if ".br" in f.rss]
    assert {"Computerworld", "Retail Dive"}.isdisjoint(f.veiculo for f in FONTES)  # opinião política; páginas 403


# ---------- item que não é notícia (tarefa 13, rodadas 1 e 2)

def feed_de(veiculo: str, itens: list[tuple]) -> list:
    """(título, resumo[, autor]) -> Noticias lidas pelo caminho de produção, com o veículo dado."""
    def item(i, t, r, autor=""):
        criador = f"<dc:creator>{escape(autor)}</dc:creator>" if autor else ""
        return (f"<item><title>{escape(t)}</title><link>https://v/{i}</link><description>{escape(r)}</description>"
                f"{criador}<pubDate>Fri, 20 Nov 2026 09:00:00 +0000</pubDate></item>")
    corpo = "".join(item(i, *dados) for i, dados in enumerate(itens))
    xml = ('<?xml version="1.0"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>'
           f"{corpo}</channel></rss>").encode()
    return coleta.ler_feed(xml, Fonte(veiculo, "tecnologia", "https://v/feed"))


@pytest.mark.parametrize("veiculo, titulo, resumo, autor", [
    ("Digital Commerce 360", "Why catalogs matter", "Sponsor content is created on behalf of Acme and does not", ""),
    ("VentureBeat", "Agents need data", "Presented by Example Data. Agents need live data to act.", ""),
    ("BleepingComputer", "More Pentests Without More Pentesters", "Resumo.", "Sponsored by Example Pentest"),
    ("BleepingComputer", "Example VPN Black Friday Deal: Get 78% off VPN plans in 2026", "Resumo.", "BleepingComputer"),
    ("BleepingComputer", "Get 30% off the best VPN today", "Resumo.", ""),
    ("The Hacker News", "Attackers Found a Way Around Dependency Pinning. This Webinar Explains How", "Resumo.", ""),
    ("ZDNET", "ZDNET’s best headphones of 2026: These two pairs left us impressed", "Resumo.", ""),
    ("ZDNET", "The best laptops of 2026", "Resumo.", ""),
    ("ZDNET", "I gave an example assistant access to my wallet, and it immediately started saving me money", "Resumo.", ""),
    ("ZDNET", "I tried the new example phone for a week", "Resumo.", ""),
    ("Practical Ecommerce", "New Ecommerce Tools: November 24, 2026", "Resumo.", ""),
    ("Search Engine Journal", "A column via @sejournal, @alguem", "Resumo.", "Matt G. Southern"),
    ("Search Engine Journal", "Top Publisher League Tables For U.S. & U.K.", "Resumo.", "Nora Whitcombe-Lee"),
    ("Search Engine Journal", "Título sem crédito", "Resumo.", "nora whitcombe-lee"),
    ("Outro Veículo", "Parceria", "Article written in partnership with Acme.", ""),
    ("Outro Veículo", "Parceria", "Resumo.", "Paid post"),
])
def test_item_que_nao_e_noticia_nao_vira_candidata(veiculo, titulo, resumo, autor):
    assert feed_de(veiculo, [(titulo, resumo, autor)]) == []


@pytest.mark.parametrize("veiculo, titulo, autor", [
    ("ZDNET", "You can turn example chatbot documents into desktop apps now – here’s how", ""),
    ("ZDNET", "Example Search's best AI model of 2026 is now free", ""),
    ("ZDNET", "Younger workers are the least interested in AI at work", ""),
    ("BleepingComputer", "Fake Black Friday deals on chat apps steal card data", "Rui Lacerda"),
    ("BleepingComputer", "Example Commerce cuts fees 20% off for merchants", "Rui Lacerda"),
    ("The Hacker News", "Hackers abuse video call webinar invites to push malware", "news@example.com"),
    ("The Hacker News", "Example CMS Warns of New Highly Critical Site Takeover Vulnerability", ""),
    ("Practical Ecommerce", "Test Your Ecommerce Site for AI Access", ""),
    ("Search Engine Journal", "Example Search Announces Ranking Update via @sejournal, @MattGSouthern", "Matt G. Southern"),
    ("Search Engine Journal", "Example Search Publishes Guidance via @sejournal, @martinibuster", "Roger Montti"),
    ("Search Engine Journal", "Título sem crédito, de colunista da casa", "ROGER MONTTI"),
    ("Outro Veículo", "Black Friday Deal: 78% off", ""),
])
def test_noticia_de_verdade_ou_de_outro_veiculo_passa_pelo_filtro(veiculo, titulo, autor):
    assert [n.veiculo for n in feed_de(veiculo, [(titulo, "Resumo.", autor)])] == [veiculo]


def test_decisao_do_autor_e_tomada_antes_de_a_limpeza_apagar_o_credito():
    [casa] = feed_de("Search Engine Journal", [("Título via @sejournal, @MattGSouthern", "r")])
    assert casa.titulo == "Título"
    assert feed_de("Search Engine Journal", [("Título via @sejournal, @MattGSouthern, @convidado", "r")]) == []


PAGINA_FORNECEDOR = ("<html><head></head><body><span itemprop='author' itemscope='' "
                     "itemtype='http://schema.org/Person'>"
                     "<meta content='The Hacker News' itemprop='name'/></span><article>{}</article></body></html>")
CORPO = "".join(f"<p>Texto da matéria, parágrafo {i}, com bastante conteúdo útil para o gestor decidir.</p>"
                for i in range(25))


def pagina(html: str):
    return lambda url: html.encode()


def test_texto_da_noticia_devolve_o_texto_de_uma_materia_comum():
    html = f"<html><body><article>{CORPO}</article></body></html>"
    assert "Texto da matéria" in coleta.texto_da_noticia("https://v/x", "ZDNET", pagina(html))


@pytest.mark.parametrize("veiculo, marcador", [
    ("VentureBeat", "Presented by EnterpriseDB"), ("BleepingComputer", "Sponsored and written by PenTestPad"),
    ("Digital Commerce 360", "Sponsor content is created on behalf of Acme"), ("ZDNET", "In partnership with Acme"),
    ("BleepingComputer", "If you buy through our links we will earn a commission"), ("ZDNET", "Paid post"),
])
def test_marcador_de_patrocinio_vale_no_texto_inteiro_da_pagina_nao_so_no_comeco(veiculo, marcador):
    html = f"<html><body><article>{CORPO}<p>{marcador}.</p></article></body></html>"
    assert coleta.texto_da_noticia("https://v/x", veiculo, pagina(html)) == ""


def test_assinatura_de_fornecedor_no_html_tira_a_pagina_do_hacker_news_e_so_dele():
    html = PAGINA_FORNECEDOR.format(CORPO)
    assert coleta.texto_da_noticia("https://v/x", "The Hacker News", pagina(html)) == ""
    assert coleta.texto_da_noticia("https://v/x", "Outro Veículo", pagina(html))
    redacao = html.replace("The Hacker News' itemprop", "Example Reporter' itemprop")
    assert coleta.texto_da_noticia("https://v/x", "The Hacker News", pagina(redacao))


def test_materia_com_menos_de_o_minimo_de_caracteres_vale_como_ilegivel():
    curta = "<html><body><article><p>" + "x " * 100 + "</p></article></body></html>"
    assert len(coleta.baixar_texto("https://v/x", pagina(curta))) < config.MIN_CARACTERES_DA_MATERIA
    assert coleta.texto_da_noticia("https://v/x", "Vercel", pagina(curta)) == ""


# ---------- teto por fonte entre as candidatas (tarefa 13, rodada 2)

def feeds_do_dia():
    """Captura sintética dos feeds de tecnologia, guardada como dado: itens inventados, em example.com, na proporção
    que motivou o teto (um veículo com 6 itens nas últimas 48 horas, outro com 5, depois 3, 2 e 1). O arquivo guarda
    o veículo; o endereço do feed vem de fontes.py."""
    dia = json.loads((DADOS / "feeds-tecnologia-2026-11-27.json").read_text(encoding="utf-8"))
    rss = {f.veiculo: f.rss for f in coleta.fontes_do_tema("tecnologia")}
    return {"agora": dia["agora"], "feeds": [{"rss": rss[f["veiculo"]], "xml": f["xml"]} for f in dia["feeds"]]}


def test_teto_por_fonte_deixa_as_primeiras_oito_com_no_maximo_dois_de_cada_veiculo(tmp_path):
    dia = feeds_do_dia()
    feeds = {f["rss"]: f["xml"].encode() for f in dia["feeds"]}
    agora = datetime.fromisoformat(dia["agora"])
    lista = coleta.candidatas("tecnologia", agora, abrir(tmp_path / "r.db"), lambda url: feeds[url])
    primeiras = [n.veiculo for n in lista[:8]]
    assert max(primeiras.count(v) for v in set(primeiras)) <= config.MAX_POR_FONTE
    assert len(set(primeiras)) >= 4


def test_teto_por_fonte_nao_faz_nenhuma_candidata_sumir(tmp_path):
    dia = feeds_do_dia()
    feeds = {f["rss"]: f["xml"].encode() for f in dia["feeds"]}
    agora = datetime.fromisoformat(dia["agora"])
    lista = coleta.candidatas("tecnologia", agora, abrir(tmp_path / "r.db"), lambda url: feeds[url])
    todas = [n for f in coleta.fontes_do_tema("tecnologia") for n in coleta._ler_fonte(f, lambda url: feeds[url])]
    recentes = {n.url for n in todas if agora - timedelta(hours=HORAS_MAX_NOTICIA) <= n.publicada_em <= agora}
    assert {n.url for n in lista} == recentes


def test_dentro_de_cada_camada_a_ordem_e_pela_data():
    base = datetime(2026, 11, 21, 12, tzinfo=timezone.utc)
    noticias = [coleta.Noticia(f"https://v/{i}", f"t{i}", "", "A" if i % 3 else "B", "ia", base - timedelta(hours=i))
                for i in range(9)]
    ordem = coleta._equilibrar_por_fonte(noticias)
    assert sorted(n.url for n in ordem) == sorted(n.url for n in noticias)
    camada0 = ordem[:2 * config.MAX_POR_FONTE]
    assert [n.publicada_em for n in camada0] == sorted((n.publicada_em for n in camada0), reverse=True)

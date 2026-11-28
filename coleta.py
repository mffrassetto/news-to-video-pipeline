"""Coleta notícias candidatas lendo os feeds RSS 2.0 e Atom de fontes.py.
Consome fontes.FONTES, config.HORAS_MAX_NOTICIA e Registro.url_indisponivel (publicada ou recusada); rede só em
baixar().
Expõe ler_feed, candidatas, baixar, baixar_texto, extrair_texto e fontes_do_tema.
"""
import html
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

import requests
import trafilatura

from config import FUSO, HORAS_MAX_NOTICIA, MAX_POR_FONTE, MIN_CARACTERES_DA_MATERIA, USER_AGENT_NAVEGADOR
from fontes import (ASSINATURA_DE_FORNECEDOR_NA_PAGINA, AUTORES_DA_CASA, CREDITOS_DA_CASA, FONTES,
                    MARCADORES_DE_PATROCINIO, NAO_E_NOTICIA_NA_PAGINA, NAO_E_NOTICIA_NO_TITULO, Fonte)
from modelos import Noticia, Tema
from registro import Registro

_log = logging.getLogger(__name__)

_TIMEOUT_SEGUNDOS = 20
_ITENS = {"item", "entry"}
_CAMPOS_DATA = ("pubDate", "published", "updated", "date")
_CAMPOS_RESUMO = ("description", "summary", "content", "encoded")
_CAMPOS_AUTOR = ("creator", "author")
_TAGS_HTML = re.compile(r"<[^>]+>")
# O Search Engine Journal termina o título com o crédito do autor ("via @sejournal, @autor"); na tela e no registro
# ele só atrapalha. Só no fim e só com @: "via" no meio da frase fica.
_CREDITO_NO_TITULO = re.compile(r"\s+via\s+(@\w+(?:\s*,\s*@\w+)*)\s*$")


def baixar(url: str) -> bytes:
    resposta = requests.get(url, headers={"User-Agent": USER_AGENT_NAVEGADOR}, timeout=_TIMEOUT_SEGUNDOS)
    resposta.raise_for_status()
    return resposta.content


def fontes_do_tema(tema: Tema) -> list[Fonte]:
    return [f for f in FONTES if f.tema == tema]


def _nome(elemento: ET.Element) -> str:
    # Remove o namespace ("{http://...}entry" vira "entry") para tratar RSS e Atom igual.
    return elemento.tag.rsplit("}", 1)[-1]


def _filho(item: ET.Element, nomes: tuple[str, ...]) -> ET.Element | None:
    por_nome = {_nome(f): f for f in reversed(list(item))}
    return next((por_nome[n] for n in nomes if n in por_nome), None)


def _texto(item: ET.Element, nomes: tuple[str, ...]) -> str:
    filho = _filho(item, nomes)
    return (filho.text or "").strip() if filho is not None else ""


def _link(item: ET.Element) -> str:
    # Atom guarda o endereço no atributo href; prefere rel="alternate" quando houver vários.
    candidatos = [f for f in item if _nome(f) == "link"]
    alternativo = next((f for f in candidatos if f.get("rel", "alternate") == "alternate"), None)
    escolhido = alternativo if alternativo is not None else (candidatos[0] if candidatos else None)
    if escolhido is None:
        return ""
    return (escolhido.get("href") or escolhido.text or "").strip()


def _limpar_html(texto: str) -> str:
    return " ".join(html.unescape(_TAGS_HTML.sub(" ", texto)).split())


def _data(texto: str) -> datetime | None:
    for interpretar in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            momento = interpretar(texto)
        except (TypeError, ValueError):
            continue
        # Data sem fuso é tratada como UTC, como o enunciado define.
        return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)
    return None


def _autor_de_fora(veiculo: str, titulo_bruto: str, autor: str) -> bool:
    """Coluna de convidado: o autor do feed (dc:creator) não é da casa, ou o crédito "via @autor" do título traz
    alguém de fora. Decide antes de a limpeza apagar o crédito. Veículo sem lista da casa não tem esta regra."""
    casa = {a.casefold() for a in AUTORES_DA_CASA.get(veiculo, ())}
    if not casa:
        return False
    credito = _CREDITO_NO_TITULO.search(titulo_bruto)
    creditados = {a.strip().casefold() for a in credito.group(1).split(",")} if credito else set()
    return bool((autor and autor.casefold() not in casa)
                or creditados - {c.casefold() for c in CREDITOS_DA_CASA[veiculo]})


def _casa(padroes, *textos: str) -> str | None:
    return next((p for p in padroes if any(re.search(p, t, re.IGNORECASE) for t in textos)), None)


def filtro_do_feed(veiculo: str, titulo: str, resumo: str, autor: str) -> str | None:
    """O padrão que tira o item do feed por não ser notícia (patrocínio no título, resumo ou autor; título de oferta,
    de review ou de webinar do veículo), ou None. Devolve o padrão, não só sim ou não, para a medição contar por
    filtro."""
    return (_casa(MARCADORES_DE_PATROCINIO, titulo, resumo, autor)
            or _casa(NAO_E_NOTICIA_NO_TITULO.get(veiculo, ()), titulo))


def filtro_da_pagina(veiculo: str, texto: str, html: str) -> str | None:
    """O padrão que tira a página por não ser notícia: patrocínio em qualquer ponto do texto, aviso de afiliado, ou a
    assinatura de fornecedor no HTML (o texto extraído não traz o autor)."""
    return (_casa(MARCADORES_DE_PATROCINIO, texto) or _casa(NAO_E_NOTICIA_NA_PAGINA.get(veiculo, ()), texto)
            or _casa([ASSINATURA_DE_FORNECEDOR_NA_PAGINA[veiculo]] if veiculo in ASSINATURA_DE_FORNECEDOR_NA_PAGINA
                     else [], html))


def _noticia(item: ET.Element, fonte: Fonte) -> Noticia | None:
    bruto = _limpar_html(_texto(item, ("title",)))
    url, titulo = _link(item), _CREDITO_NO_TITULO.sub("", bruto)
    publicada_em = _data(_texto(item, _CAMPOS_DATA))
    if not (url and titulo and publicada_em):
        return None
    resumo, autor = _limpar_html(_texto(item, _CAMPOS_RESUMO)), _limpar_html(_texto(item, _CAMPOS_AUTOR))
    if _autor_de_fora(fonte.veiculo, bruto, autor) or filtro_do_feed(fonte.veiculo, titulo, resumo, autor):
        return None
    return Noticia(url, titulo, resumo, fonte.veiculo, fonte.tema, publicada_em)


def ler_feed(xml: bytes, fonte: Fonte) -> list[Noticia]:
    try:
        raiz = ET.fromstring(xml)
    except ET.ParseError:
        return []
    noticias = (_noticia(item, fonte) for item in raiz.iter() if _nome(item) in _ITENS)
    return [n for n in noticias if n is not None]


def _ler_fonte(fonte: Fonte, baixar_feed: Callable[[str], bytes]) -> list[Noticia]:
    try:
        noticias = ler_feed(baixar_feed(fonte.rss), fonte)
    except Exception as erro:  # um veículo fora do ar não pode derrubar a coleta inteira
        _log.warning("Feed de %s falhou: %s", fonte.veiculo, type(erro).__name__)
        return []
    if not noticias:
        _log.warning("Feed de %s sem itens legíveis", fonte.veiculo)
    return noticias


def candidatas(
    tema: Tema, agora: datetime, registro: Registro, baixar: Callable[[str], bytes]
) -> list[Noticia]:
    limite = agora - timedelta(hours=HORAS_MAX_NOTICIA)
    hoje = agora.astimezone(FUSO).date()
    todas = (n for f in fontes_do_tema(tema) for n in _ler_fonte(f, baixar))
    # Data no futuro é erro do feed e ordenaria a notícia na frente de todas.
    recentes = [
        n for n in todas
        if limite <= n.publicada_em <= agora and not registro.url_indisponivel(n.url, hoje)
    ]
    # Um veículo pode publicar a mesma matéria em dois feeds (tag e geral): fica a primeira.
    unicas: dict[str, Noticia] = {}
    for noticia in recentes:
        unicas.setdefault(noticia.url, noticia)
    return _equilibrar_por_fonte(sorted(unicas.values(), key=lambda n: n.publicada_em, reverse=True))


def _equilibrar_por_fonte(por_data: list[Noticia]) -> list[Noticia]:
    """Ordem em que as candidatas vão ao modelo: no máximo config.MAX_POR_FONTE por veículo em cada camada, e dentro da
    camada pela data. Dois sites de segurança com 30 itens não ocupam mais a lista que os outros; nada sai: o que
    passa do teto de um veículo fica para a camada seguinte, e roteiro.escolher lê o começo da lista."""
    posicao: dict[str, int] = {}
    camadas = []
    for noticia in por_data:
        posicao[noticia.veiculo] = posicao.get(noticia.veiculo, -1) + 1
        camadas.append(posicao[noticia.veiculo] // MAX_POR_FONTE)
    return [n for _, n in sorted(zip(camadas, por_data), key=lambda par: par[0])]  # estável: a data se mantém


def extrair_texto(html_pagina: str | bytes) -> str:
    return trafilatura.extract(html_pagina) or ""


def baixar_texto(url: str, baixar: Callable[[str], bytes] = baixar) -> str:
    # Bytes crus: o trafilatura detecta a codificação de páginas em ISO-8859-1.
    return extrair_texto(baixar(url))


def texto_da_noticia(url: str, veiculo: str, baixar: Callable[[str], bytes] = baixar) -> str:
    """O texto de uma matéria de notícia, ou "" se a página não serve: patrocinada, de fornecedor, ou curta demais
    (nota de versão de poucas linhas não rende vídeo). "" vale como página ilegível para quem chama."""
    paginas: dict[str, bytes] = {}

    def guardar(endereco: str) -> bytes:
        paginas[endereco] = baixar(endereco)
        return paginas[endereco]

    texto = baixar_texto(url, guardar)
    html = paginas.get(url, b"").decode("utf-8", errors="replace")
    if len(texto) < MIN_CARACTERES_DA_MATERIA or filtro_da_pagina(veiculo, texto, html):
        return ""
    return texto

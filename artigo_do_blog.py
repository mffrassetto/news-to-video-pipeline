"""O artigo de domingo como o blog o recebe: a seção de fontes que o código acrescenta, o HTML e o que o WordPress
deste site recusaria. Consome o Resumo (texto do modelo, itens e fontes) e a biblioteca markdown.
Expõe TITULO_DAS_FONTES, endereco_da_fonte, secao_de_fontes, artigo_completo, html_do_artigo e motivos_do_artigo,
a única validação do artigo: as travas a chamam antes da prévia e o publicador antes de publicar.
"""
import re
from urllib.parse import urlsplit, urlunsplit

import markdown

from modelos import Resumo

TITULO_DAS_FONTES = "Fontes"
# Nome da fonte quando nem o veículo (com símbolo que o blog recusa) nem a URL dão um nome seguro.
ROTULO_SEM_ENDERECO = "fonte"
# Veículo com um destes no nome não vai como texto do link: & corrompe no WordPress, os outros quebram o markdown.
_INSEGUROS_NO_ROTULO = set("&<>[]")
# Na URL, só o que quebraria o link de markdown ou viraria HTML cru (e motivo de recusa que o modelo não corrige,
# porque a URL é do veículo); o resto segue como o veículo publicou.
_TROCAS_NA_URL = str.maketrans({" ": "%20", "(": "%28", ")": "%29", '"': "%22", "<": "%3C", ">": "%3E"})
# ">" no começo da linha é citação do markdown e não vira entidade; no meio da frase vira "&gt;".
_MARCA_DE_CITACAO = re.compile(r"^\s{0,3}(?:>\s?)+")
_CONTEXTO = 12  # caracteres de cada lado do símbolo no retorno ao modelo


# ---------- seção de fontes

def _servidor(url: str):
    """(partes da URL, "domínio[:porta]" sem usuário nem senha), ou None se a URL não tem como ser lida: o endereço
    de uma fonte nunca publica a credencial que o veículo, por descuido, tenha posto nele."""
    try:
        partes = urlsplit(url)
        dominio, porta = partes.hostname, partes.port
    except ValueError:
        return None
    if not dominio:
        return None
    dominio = f"[{dominio}]" if ":" in dominio else dominio
    return partes, f"{dominio}:{porta}" if porta else dominio


def endereco_da_fonte(url: str) -> str | None:
    """O link que vai ao blog, ou None se a URL é ilegível (a fonte sai só com o nome do veículo). Sem "&", a URL
    como veio, sem credencial. Com "&" (o WordPress o corrompe) vira o endereço do veículo, esquema e domínio: cortar a
    query deixava de apontar a matéria e podia apontar outra página."""
    lida = _servidor(url)
    if lida is None:
        return None
    partes, servidor = lida
    if "&" in url:
        return f"{partes.scheme}://{servidor}/".translate(_TROCAS_NA_URL)
    return urlunsplit((partes.scheme, servidor, partes.path, partes.query, partes.fragment)).translate(_TROCAS_NA_URL)


def _rotulo(veiculo: str, url: str) -> str:
    if _INSEGUROS_NO_ROTULO & set(veiculo) or not veiculo.strip():
        lida = _servidor(url)
        return lida[1].removeprefix("www.") if lida else ROTULO_SEM_ENDERECO
    return veiculo


def secao_de_fontes(itens: list[tuple[str, str]], fontes: list[str]) -> str:
    """A seção final, montada pelo código (o modelo não escreve link): o veículo e o link de cada item, na ordem; sem
    link quando a URL não dá para ler."""
    linhas = []
    for (veiculo, _), url in zip(itens, fontes):
        endereco = endereco_da_fonte(url)
        rotulo = _rotulo(veiculo, url)
        linhas.append(f"- [{rotulo}]({endereco})" if endereco else f"- {rotulo}")
    return f"## {TITULO_DAS_FONTES}\n\n" + "\n".join(linhas)


def artigo_completo(resumo: Resumo) -> str:
    """O artigo que a dona lê na prévia, que as travas conferem e que o blog publica: o texto do modelo e a seção de
    fontes no fim. O registro guarda só o texto do modelo; a seção é sempre remontada daqui, nunca escrita à mão."""
    return f"{resumo.artigo_markdown.rstrip()}\n\n{secao_de_fontes(resumo.itens, resumo.fontes)}"


# ---------- HTML e validação

def html_do_artigo(texto: str) -> str:
    # O corpo vem de modelo de linguagem sobre notícia de terceiros: HTML cru não entra.
    if "<" in texto:
        raise ValueError("Markdown com '<' recusado: HTML cru não é aceito no artigo")
    return markdown.markdown(texto)


def _trechos(texto: str, simbolo: str) -> list[str]:
    padrao = rf".{{0,{_CONTEXTO}}}{re.escape(simbolo)}.{{0,{_CONTEXTO}}}"
    return list(dict.fromkeys(m.group(0) for m in re.finditer(padrao, texto)))


def _motivos_de_ecomercial(textos: list[str]) -> list[str]:
    """Mostra onde está o & (nome próprio como L&PM é o caso comum): sem o contexto o modelo não acha.
    Nunca sugere trocar o símbolo no nome: isso mutilou "L&PM" em "L PM"."""
    trechos = dict.fromkeys(t for texto in textos for t in _trechos(texto, "&"))
    return [f"artigo: contém o caractere & em «{t}»; reformule a frase para não citar esse nome, usando só o que a "
            "matéria diz (por exemplo, 'a editora'), sem acrescentar qualificação, e nunca altere nem mutile um nome "
            "próprio" for t in trechos]


def _motivos_de_html(markdown_do_artigo: str) -> list[str]:
    motivos = [f"artigo: contém o caractere < em «{t}»; o blog não aceita esse símbolo (seria HTML cru): escreva a "
               "comparação em palavras ('menos de', 'antes de')" for t in _trechos(markdown_do_artigo, "<")]
    for linha in markdown_do_artigo.splitlines():
        resto = _MARCA_DE_CITACAO.sub("", linha)
        motivos += [f"artigo: contém o caractere > em «{t}», que o blog transforma em &gt; e recusa; escreva em "
                    "palavras (um caminho de menu vira 'em Configurações, na parte de Privacidade'; uma comparação "
                    "vira 'mais de')" for t in _trechos(resto, ">")]
    return motivos


def motivos_do_artigo(titulo: str, descricao: str, markdown_do_artigo: str) -> list[str]:
    """O que o publicador recusaria, com o trecho de cada símbolo, para o modelo corrigir; vazio = o blog aceita.
    Título e descrição vão crus ao WordPress; o corpo vai convertido, e nenhum "&" pode sair da conversão."""
    motivos = _motivos_de_ecomercial([titulo, descricao, markdown_do_artigo]) + _motivos_de_html(markdown_do_artigo)
    if not motivos and "&" in html_do_artigo(markdown_do_artigo):
        motivos.append("artigo: o texto convertido para o blog contém o caractere & (entidade HTML); reescreva sem "
                       "símbolos como < > &")
    return motivos

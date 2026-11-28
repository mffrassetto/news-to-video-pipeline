"""Monta a legenda de cada rede a partir da legenda, hashtags e fontes do roteiro.
Consome o tipo Rede de modelos.py; é puro, sem rede nem modelo.
Expõe LIMITE_LEGENDA, montar e conferir (trava antes de publicar, inclusive veículo no corpo).
"""
import re
from collections.abc import Sequence

from modelos import Rede
from travas import motivos_de_veiculo_na_legenda

LIMITE_LEGENDA = 2200  # menor teto entre as três redes
MAX_HASHTAGS_TIKTOK_INSTAGRAM = 5
MAX_HASHTAGS_FACEBOOK = 2
REDES: tuple[Rede, ...] = ("tiktok", "instagram", "facebook")
_MAX_HASHTAGS: dict[Rede, int] = {
    "tiktok": MAX_HASHTAGS_TIKTOK_INSTAGRAM,
    "instagram": MAX_HASHTAGS_TIKTOK_INSTAGRAM,
    "facebook": MAX_HASHTAGS_FACEBOOK,
}
# Remove a frase inteira: tirar só o "link na bio" deixaria "Siga o para ver mais."
_FRASE_LINK_NA_BIO = re.compile(r"[^.!?\n]*\blink na bio\b[^.!?\n]*[.!?]?", re.IGNORECASE)
_SEPARADOR = "\n\n"
# Linhas que o código monta: fonte com link, link do artigo e hashtags. O resto é o corpo do modelo.
_LINHA_DO_CODIGO = re.compile(r"^(Fonte: https?://\S+|Leia o artigo: https?://\S+|#.*)$")


def _etiquetas(hashtags: list[str], maximo: int) -> str:
    limpas = [h.lstrip("#").strip() for h in hashtags]
    return " ".join(f"#{h}" for h in [h for h in limpas if h][:maximo])


def _corpo_facebook(legenda: str, artigo_url: str | None) -> str:
    # No Facebook o link é clicável, então a chamada "link na bio" não faz sentido.
    return _FRASE_LINK_NA_BIO.sub("", legenda) if artigo_url else legenda


def _cortar_corpo(corpo: str, espaco: int) -> str:
    if len(corpo) <= espaco:
        return corpo
    if espaco < 2:
        raise ValueError("Sem espaço para o corpo da legenda após fontes e hashtags.")
    cortado = corpo[:espaco - 1]
    limite_palavra = cortado.rfind(" ")
    if limite_palavra > 0 and corpo[espaco - 1] != " ":
        cortado = cortado[:limite_palavra]
    return cortado.rstrip() + "…"


def _montar_rede(rede: Rede, legenda: str, hashtags: list[str], fontes: list[str],
                 artigo_url: str | None) -> str:
    corpo = (_corpo_facebook(legenda, artigo_url) if rede == "facebook" else legenda).strip()
    linhas_fonte = [f"Fonte: {url}" for url in fontes]
    if rede == "facebook" and artigo_url:
        linhas_fonte.insert(0, f"Leia o artigo: {artigo_url}")
    etiquetas = _etiquetas(hashtags, _MAX_HASHTAGS[rede])
    rodape = _SEPARADOR.join(bloco for bloco in ("\n".join(linhas_fonte), etiquetas) if bloco)
    if len(rodape) > LIMITE_LEGENDA:
        raise ValueError(f"Fontes e hashtags de {rede} passam do limite de {LIMITE_LEGENDA}.")
    if not corpo:
        return rodape
    corpo = _cortar_corpo(corpo, LIMITE_LEGENDA - len(rodape) - len(_SEPARADOR))
    return _SEPARADOR.join(bloco for bloco in (corpo, rodape) if bloco)


def montar(legenda: str, hashtags: list[str], fontes: list[str],
           artigo_url: str | None) -> dict[Rede, str]:
    return {rede: _montar_rede(rede, legenda, hashtags, fontes, artigo_url) for rede in REDES}


def _corpo(texto: str) -> str:
    return "\n".join(l for l in texto.splitlines() if not _LINHA_DO_CODIGO.match(l.strip()))


def conferir(legendas: dict[Rede, str], fontes: list[str], veiculos: Sequence[str] = ()) -> list[str]:
    """Devolve os motivos de reprovação; lista vazia significa aprovada."""
    motivos = [f"Falta a legenda de {rede}." for rede in REDES if rede not in legendas]
    for rede, texto in legendas.items():
        if len(texto) > LIMITE_LEGENDA:
            motivos.append(f"Legenda de {rede} passa do limite de {LIMITE_LEGENDA} caracteres.")
        ausentes = [url for url in fontes if url not in texto]
        if ausentes:
            motivos.append(f"Legenda de {rede} não traz a fonte: {', '.join(ausentes)}.")
        no_corpo = motivos_de_veiculo_na_legenda(_corpo(texto), veiculos)
        if no_corpo:
            motivos.append(f"Legenda de {rede}, no corpo: {'; '.join(no_corpo)}.")
    return motivos

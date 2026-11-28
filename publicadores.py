"""Publica o vídeo (Buffer, com hospedagem no R2) e o artigo semanal (WordPress).
Consome config (User-Agent, canais, prazos), modelos.Rede, artigo_do_blog (HTML e validação do artigo) e clientes
HTTP/S3 injetáveis; rede só nas chamadas reais.
Expõe Buffer, Hospedagem, WordPress, PublicadorDeArtigo, PublicacaoParcial, HospedagemFalhou, ArtigoFalhou e BufferFalhou.
Nenhum token, chave ou senha entra em log, mensagem de erro ou repr.
"""
import html
import mimetypes
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

import requests

from artigo_do_blog import html_do_artigo, motivos_do_artigo
from config import FUSO, TIMEOUT_HTTP_CURTO_S, TIMEOUT_PUBLICACAO_S, USER_AGENT_NAVEGADOR
from modelos import Rede

URL_BUFFER = "https://api.buffer.com"
# Upload de capa é a chamada de artigo mais lenta; o resto usa o prazo curto.
_TIMEOUT_UPLOAD_S = 120
_DIAS_ADIANTE_DO_ENSAIO = 365
_MUTACAO_CRIAR_POST = """
mutation CriarPost($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess { post { id status error { message } } }
    ... on MutationError { message }
  }
}
"""
_MUTACAO_APAGAR_POST = """
mutation ApagarPost($input: DeletePostInput!) {
  deletePost(input: $input) { __typename }
}
"""
_CONSULTA_POST = """
query EstadoDoPost($input: PostInput!) {
  post(input: $input) { status error { message } }
}
"""
# Metadados que o Buffer exige por rede (NOTAS-VERIFICACAO.md); TikTok não exige nenhum.
_METADADOS: dict[Rede, dict] = {
    "instagram": {"instagram": {"type": "reel", "shouldShareToFeed": True}},
    "facebook": {"facebook": {"type": "reel"}},
}


class PublicacaoParcial(Exception):
    """Nem tudo saiu. feitas: publicadas; falhas: recusadas; incertas: sem resposta confiável (podem ter saído)."""

    def __init__(self, feitas: dict[Rede, str], falhas: dict[Rede, str], incertas: dict[Rede, str] | None = None):
        self.feitas = feitas
        self.falhas = falhas
        self.incertas = incertas or {}
        super().__init__(
            f"Publicação incompleta. Feitas: {sorted(feitas) or 'nenhuma'}. "
            f"Recusadas: {falhas or 'nenhuma'}. Incertas: {self.incertas or 'nenhuma'}."
        )


class HospedagemFalhou(Exception):
    def __init__(self, motivo: str):
        self.motivo = motivo
        super().__init__(f"Hospedagem do vídeo falhou: {motivo}")


class ArtigoFalhou(Exception):
    def __init__(self, motivo: str):
        self.motivo = motivo
        super().__init__(f"Publicação do artigo falhou: {motivo}")


class BufferFalhou(Exception):
    """Chamada ao Buffer sem desfecho utilizável."""


class _Recusada(BufferFalhou):
    """O Buffer disse não: sabemos que nada foi publicado."""


class _Incerta(BufferFalhou):
    """Sem resposta confiável: o post pode ou não ter sido criado."""


def _motivo_de_excecao(erro: Exception) -> str:
    # Só o tipo: a mensagem de uma exceção de rede pode carregar cabeçalhos.
    return f"erro inesperado ({type(erro).__name__})"


class Buffer:
    def __init__(self, token: str, canais: dict[Rede, str], http=requests):
        self._cabecalhos = {"Authorization": f"Bearer {token}"}
        self._canais = canais
        self._http = http

    def __repr__(self) -> str:
        return f"Buffer(canais={sorted(self._canais)})"

    def publicar(
        self,
        video_url: str,
        legendas: dict[Rede, str],
        ja_publicadas: dict[Rede, str],
        ensaio: bool = False,
        agora: datetime | None = None,
    ) -> dict[Rede, str]:
        feitas = dict(ja_publicadas)
        falhas: dict[Rede, str] = {}
        incertas: dict[Rede, str] = {}
        # Tenta todas as pendentes: uma rede fora do ar não pode travar as outras.
        for rede, legenda in legendas.items():
            if rede in ja_publicadas:
                continue
            try:
                feitas[rede] = self._publicar_uma(rede, video_url, legenda, ensaio, agora)
            except _Recusada as motivo:
                falhas[rede] = str(motivo)
            except _Incerta as motivo:
                incertas[rede] = str(motivo)
            except Exception as erro:
                incertas[rede] = _motivo_de_excecao(erro)
        if falhas or incertas:
            raise PublicacaoParcial(feitas, falhas, incertas)
        return feitas

    def estado(self, post_id: str) -> tuple[str, str | None]:
        """Status e mensagem de erro do post, para conferir o desfecho assíncrono depois."""
        corpo = self._graphql(_CONSULTA_POST, {"input": {"id": post_id}}, TIMEOUT_HTTP_CURTO_S)
        try:
            post = corpo["data"]["post"]
            erro = post["error"]
            return post["status"], (erro or {}).get("message")
        except (KeyError, TypeError, AttributeError):
            raise _Incerta("resposta fora do formato esperado") from None

    def apagar(self, post_id: str) -> bool:
        try:
            corpo = self._graphql(_MUTACAO_APAGAR_POST, {"input": {"id": post_id}}, TIMEOUT_HTTP_CURTO_S)
            return corpo["data"]["deletePost"]["__typename"] == "DeletePostSuccess"
        except Exception:
            return False

    def _publicar_uma(self, rede: Rede, video_url: str, legenda: str, ensaio: bool, agora: datetime | None) -> str:
        canal = self._canais.get(rede)
        if not canal:
            raise _Recusada("canal não configurado")
        entrada = _entrada_do_post(canal, rede, video_url, legenda, ensaio, agora)
        corpo = self._graphql(_MUTACAO_CRIAR_POST, {"input": entrada}, TIMEOUT_PUBLICACAO_S)
        if ensaio:
            # Apaga antes de classificar: um post criado em estado de erro também fica no Buffer.
            self._apagar_ensaio(_id_criado(corpo))
        return _id_do_post(corpo)

    def _apagar_ensaio(self, post_id: str | None) -> None:
        if post_id and not self.apagar(post_id):
            raise _Incerta(f"post de ensaio {post_id} criado e não apagado; apague no Buffer")

    def _graphql(self, consulta: str, variaveis: dict, timeout: int) -> dict:
        try:
            resposta = self._http.post(
                URL_BUFFER,
                json={"query": consulta, "variables": variaveis},
                headers=self._cabecalhos,
                timeout=timeout,
            )
            return _corpo_de_resposta(resposta)
        except BufferFalhou:
            raise
        except Exception as erro:
            raise _Incerta(_motivo_de_excecao(erro)) from None


def _corpo_de_resposta(resposta) -> dict:
    status = resposta.status_code
    if 400 <= status < 500:
        raise _Recusada(f"HTTP {status}")
    if status != 200:
        raise _Incerta(f"HTTP {status}")
    try:
        corpo = resposta.json()
    except ValueError:
        raise _Incerta("resposta 200 que não é JSON") from None
    if not isinstance(corpo, dict):
        raise _Incerta("resposta fora do formato esperado")
    return corpo


def _entrada_do_post(canal: str, rede: Rede, video_url: str, legenda: str, ensaio: bool, agora: datetime | None) -> dict:
    entrada = {
        "channelId": canal,
        "text": legenda,
        "assets": [{"video": {"url": video_url}}],
        "mode": "shareNow",
        "schedulingType": "automatic",
        "needsApproval": False,
        "tagIds": [],
    }
    if rede in _METADADOS:
        entrada["metadata"] = _METADADOS[rede]
    if ensaio:
        # Rascunho agendado para daqui a um ano: se o Buffer ignorar o rascunho, nada sai agora.
        entrada["mode"] = "customScheduled"
        entrada["dueAt"] = ((agora or datetime.now(FUSO)) + timedelta(days=_DIAS_ADIANTE_DO_ENSAIO)).isoformat()
        entrada["saveToDraft"] = True
    return entrada


def _id_criado(corpo: dict) -> str | None:
    """Id do post que o Buffer criou, com ou sem erro; None se nada foi criado."""
    try:
        return corpo["data"]["createPost"]["post"]["id"] or None
    except (KeyError, TypeError):
        return None


def _id_do_post(corpo: dict) -> str:
    # O Buffer devolve erro de negócio com HTTP 200, dentro de data, como união.
    try:
        carga = corpo["data"]["createPost"]
        tipo = carga["__typename"]
        if tipo != "PostActionSuccess":
            raise _Recusada(f"{tipo}: {carga.get('message', 'sem mensagem')}")
        post = carga["post"]
        erro = post.get("error")
        if erro or post.get("status") == "error":
            raise _Recusada(f"post com erro: {(erro or {}).get('message') or 'status error'}")
        if not post.get("id"):
            raise _Incerta("sucesso sem id de post")
        return post["id"]
    except (KeyError, TypeError, AttributeError):
        raise _Incerta("resposta fora do formato esperado") from None


class Hospedagem:
    def __init__(
        self, conta: str, chave: str, segredo: str, bucket: str, url_publica: str, cliente=None, http=requests
    ):
        self._bucket = bucket
        self._url_publica = url_publica.rstrip("/")
        self._http = http
        self._cliente = cliente or _cliente_r2(conta, chave, segredo)

    def __repr__(self) -> str:
        return f"Hospedagem(bucket={self._bucket!r}, url_publica={self._url_publica!r})"

    def enviar(self, video: Path, nome: str) -> str:
        # Sufixo aleatório: a URL não pode ser adivinhável antes da publicação.
        chave = f"{nome}-{secrets.token_hex(4)}.mp4"
        try:
            self._cliente.upload_file(str(video), self._bucket, chave, ExtraArgs={"ContentType": "video/mp4"})
        except Exception as erro:
            # Só o tipo: a mensagem do boto3 pode trazer a chave de acesso.
            raise HospedagemFalhou(f"envio ao bucket falhou ({type(erro).__name__})") from None
        url = f"{self._url_publica}/{chave}"
        try:
            self._conferir_que_responde(url)
        except HospedagemFalhou:
            self._apagar_sem_falhar(chave)
            raise
        return url

    def _conferir_que_responde(self, url: str) -> None:
        try:
            resposta = self._http.head(url, timeout=TIMEOUT_HTTP_CURTO_S, allow_redirects=True)
        except Exception as erro:
            raise HospedagemFalhou(f"erro de transporte na conferência ({type(erro).__name__})") from None
        tipo = resposta.headers.get("Content-Type", "")
        if resposta.status_code != 200 or not tipo.startswith("video/"):
            raise HospedagemFalhou(f"URL pública não serve o vídeo (HTTP {resposta.status_code}, tipo '{tipo}')")

    def _apagar_sem_falhar(self, chave: str) -> None:
        # Melhor esforço: o erro que importa é o da conferência. O que sobrar fica no bucket, como todo vídeo
        # publicado: apagar arquivos do R2 ainda é decisão da dona (README).
        try:
            self._cliente.delete_object(Bucket=self._bucket, Key=chave)
        except Exception:
            pass


def _cliente_r2(conta: str, chave: str, segredo: str):
    import boto3  # importado aqui: os testes injetam o cliente e não precisam da dependência pesada

    return boto3.client(
        "s3",
        endpoint_url=f"https://{conta}.r2.cloudflarestorage.com",
        aws_access_key_id=chave,
        aws_secret_access_key=segredo,
        region_name="auto",
    )


class PublicadorDeArtigo(Protocol):
    def publicar(
        self, titulo: str, descricao: str, markdown: str, capa: Path, slug: str, rascunho: bool = False
    ) -> str: ...

    def responde(self, url: str, titulo: str) -> bool: ...


_STATUS_QUE_JA_OCUPAM_O_SLUG = "publish,draft,future,pending"
_LINK_CANONICAL = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_TROCAS_TIPOGRAFICAS = str.maketrans({
    "‘": "'", "’": "'", "′": "'",
    "“": '"', "”": '"', "„": '"',
    "–": "-", "—": "-",
    "×": "x",
})


class WordPress:
    def __init__(self, base: str, usuario: str, senha_app: str, categoria_id: int, http=requests):
        self._base = base.rstrip("/")
        self._auth = (usuario, senha_app)
        self._categoria_id = categoria_id
        self._http = http

    def __repr__(self) -> str:
        return f"WordPress(base={self._base!r}, categoria_id={self._categoria_id})"

    def publicar(
        self, titulo: str, descricao: str, markdown: str, capa: Path, slug: str, rascunho: bool = False
    ) -> str:
        # A mesma validação das travas (artigo_do_blog): o que passou na prévia passa aqui.
        motivos = motivos_do_artigo(titulo, descricao, markdown)
        if motivos:
            raise ValueError("; ".join(motivos))
        conteudo = html_do_artigo(markdown)
        _recusar_e_comercial(capa.name)
        _recusar_nome_nao_ascii(capa.name)
        existente = self._post_com_slug(slug)
        if existente:
            return _link_do_existente(existente, rascunho)
        imagem = self._enviar_capa(capa)
        post = self._chamar("posts", json={
            "slug": slug,
            "status": "draft" if rascunho else "publish",
            "title": titulo,
            "content": conteudo,
            "excerpt": descricao,
            "categories": [self._categoria_id],
            "featured_media": imagem["id"],
        })
        return _campo_obrigatorio(post, "link")

    def responde(self, url: str, titulo: str) -> bool:
        try:
            resposta = self._http.get(url, headers=_cabecalhos_de_navegador(), timeout=TIMEOUT_HTTP_CURTO_S)
        except Exception:
            return False
        # Redirecionamento para a home ou para uma listagem pode trazer o título sem ser o post.
        if resposta.status_code != 200 or not _mesma_url(resposta.url, url):
            return False
        pagina = resposta.text
        return _canonical_aponta_para(pagina, url) or _normalizar(titulo) in _normalizar(pagina)

    def _post_com_slug(self, slug: str) -> dict | None:
        achados = self._requisitar(
            "get", "posts", params={"slug": slug, "status": _STATUS_QUE_JA_OCUPAM_O_SLUG}, auth=self._auth,
        )
        if not isinstance(achados, list) or not all(isinstance(a, dict) for a in achados):
            raise ArtigoFalhou("resposta da consulta de slug fora do formato esperado")
        return achados[0] if achados else None

    def _enviar_capa(self, capa: Path) -> dict:
        tipo = mimetypes.guess_type(capa.name)[0] or "application/octet-stream"
        return self._chamar("media", data=capa.read_bytes(), timeout=_TIMEOUT_UPLOAD_S, extras={
            "Content-Type": tipo,
            "Content-Disposition": f'attachment; filename="{capa.name}"',
        })

    def _chamar(self, recurso: str, extras: dict | None = None, timeout: int = TIMEOUT_HTTP_CURTO_S, **corpo):
        resultado = self._requisitar("post", recurso, extras=extras, timeout=timeout, auth=self._auth, **corpo)
        if not isinstance(resultado, dict):
            raise ArtigoFalhou(f"resposta de {recurso} fora do formato esperado")
        return resultado

    def _requisitar(self, metodo: str, recurso: str, extras: dict | None = None, timeout: int = TIMEOUT_HTTP_CURTO_S, **argumentos):
        try:
            resposta = getattr(self._http, metodo)(
                f"{self._base}/wp-json/wp/v2/{recurso}",
                headers={**_cabecalhos_de_navegador(), **(extras or {})},
                timeout=timeout,
                **argumentos,
            )
            if resposta.status_code not in (200, 201):
                raise ArtigoFalhou(f"{recurso} respondeu HTTP {resposta.status_code}")
            return resposta.json()
        except ArtigoFalhou:
            raise
        except Exception as erro:
            # Só o tipo: a mensagem de uma exceção de rede pode carregar cabeçalhos.
            raise ArtigoFalhou(f"erro em {recurso} ({type(erro).__name__})") from None


def _link_do_existente(post: dict, rascunho: bool) -> str:
    # Publicação real não pode devolver o link de um rascunho como se estivesse no ar.
    if not rascunho and post.get("status") != "publish":
        raise ArtigoFalhou(f"existe um post não publicado com esse slug (status {post.get('status')!r})")
    return _campo_obrigatorio(post, "link")


def _mesma_url(uma: str, outra: str) -> bool:
    return uma.rstrip("/") == outra.rstrip("/")


def _cabecalhos_de_navegador() -> dict:
    return {"User-Agent": USER_AGENT_NAVEGADOR}


def _campo_obrigatorio(dados, campo: str):
    try:
        valor = dados[campo]
    except (KeyError, TypeError, IndexError):
        valor = None
    if not valor:
        raise ArtigoFalhou(f"resposta sem '{campo}'")
    return valor


def _recusar_e_comercial(nome: str) -> None:
    # O WordPress deste site transforma "&" em "&#038;" (CLAUDE.md, seção 3); no nome da capa também.
    if "&" in nome:
        raise ValueError("Nome de arquivo da capa com '&' recusado: o WordPress deste site corrompe e-comercial")


def _recusar_nome_nao_ascii(nome: str) -> None:
    if not nome.isascii():
        raise ValueError("Nome de arquivo da capa recusado: use apenas ASCII")


def _normalizar(texto: str) -> str:
    texto = html.unescape(texto).translate(_TROCAS_TIPOGRAFICAS).replace("…", "...")
    return " ".join(texto.split()).casefold()


def _canonical_aponta_para(pagina: str, url: str) -> bool:
    for tag in _LINK_CANONICAL.findall(pagina):
        if re.search(r"""rel=["']canonical["']""", tag, re.IGNORECASE):
            href = re.search(r"""href=["']([^"']+)["']""", tag, re.IGNORECASE)
            if href and _mesma_url(html.unescape(href.group(1)), url):
                return True
    return False

"""Monta o conteúdo do dia (notícia com tema alternativo, perene do blog ou resumo da semana) com a marca sensível.
Consome coleta, roteiro, pauta, travas, legendas, video e chamadas; lê (sem gravar) o registro e a rede.
Expõe Conteudo, VideoGerado, DiaSemConteudo, TEXTO_RESERVA(_DA_TROCA), montar_conteudo (com o perene de reserva),
montar_troca, conteudo_gravado, url_da_fila, marca_do_resumo, reescrever, gerar_video, montar_legendas e motivos,
texto_da_previa, semana, pasta_da_versao, pasta_da_fala, peca_em_json/de_json, termos_proibidos, registro_da_amostra
e amostra.
"""
import html
import json
import logging
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import get_args
from urllib.parse import urlparse

import audio
import chamadas
import coleta
import config
import legendas
import pauta
import roteiro
import video
from aprovacao import TEXTO_PAUTA_SENSIVEL
from modelos import Noticia, Resumo, Roteiro, Tema, TipoDia
from travas import QTD_ITENS_RESUMO

log = logging.getLogger("rotina")

NOME_VIDEO = "video.mp4"
NOME_CAPA = "capa.png"  # ASCII: o WordPress recusa nome de capa com acento
# Na amostra: a marca de pauta sensível com o motivo. O relatorio.json ao lado é o da captura (uma entrada por tela,
# lido pela conferência do vídeo), por isso a marca vai num arquivo seu.
NOME_PAUTA = "pauta.json"
# Na amostra: cada chamada ao modelo e os motivos de cada tentativa (lidos, não inferidos, quando o dia reprova).
NOME_CHAMADAS = "chamadas.json"
ROTULO_CAPA_RESUMO = "Resumo da semana"
TEXTO_RESERVA = "Conteúdo de reserva: o roteiro da notícia «{titulo}» não passou nas travas ({motivos})."
TEXTO_RESERVA_DA_TROCA = "Conteúdo de reserva: depois da troca de pauta, não achei outra notícia que sirva."
# Os primeiros motivos bastam para a dona entender; a lista inteira fica no registro do dia.
MOTIVOS_NA_RESERVA = 3
# Nome que vai na tela do fato e na trava de veículo quando a fonte é o próprio blog.
VEICULO_BLOG = f"Blog da {config.NOME_DA_MARCA}"
# Noticia exige um tema; o do artigo do blog só alimenta o roteiro, que não o usa.
TEMA_DO_BLOG: Tema = "sites"
TEMAS: tuple[Tema, ...] = get_args(Tema)
# Matéria que o trafilatura não consegue ler é trocada pela próxima candidata, até este limite.
MAX_MATERIAS_ILEGIVEIS = 3
# 100 é o máximo da REST do WordPress por página: a fila do perene cabe numa só.
POSTS_NA_FILA_DO_BLOG = 100
Peca = Roteiro | Resumo


class DiaSemConteudo(Exception):
    """O dia não tem conteúdo aprovado. `recusadas`: as URLs cujo roteiro ou vídeo as travas reprovaram, que a
    montagem registra para não voltarem (registro.RECUSA_REPROVADO)."""

    def __init__(self, motivos: list[str], recusadas: list[str] | None = None):
        super().__init__("; ".join(motivos))
        self.motivos = motivos
        self.recusadas = recusadas or []


@dataclass(frozen=True)
class Conteudo:
    tipo: TipoDia
    peca: Peca
    tema: Tema | None = None
    url: str | None = None
    titulo: str | None = None
    veiculo: str | None = None
    publicada_em: str | None = None
    texto_fonte: str | None = None
    artigo_url: str | None = None  # sábado: o artigo do blog que o vídeo divulga
    marca: pauta.Marca = pauta.SEM_MARCA
    # Perene de reserva num dia de notícia: por que a notícia ficou de fora (vai na prévia), e a URL dela.
    reserva: str | None = None
    recusadas: tuple[str, ...] = ()


@dataclass(frozen=True)
class VideoGerado:
    mp4: Path
    capa: Path | None
    duracao_s: float
    motivos: list[str]
    audio: audio.ResultadoDoAudio


# ---------- montagem

def montar_conteudo(data: date, agora: datetime, deps, semana_dada: list[dict] | None = None) -> Conteudo:
    """Escolhe a fonte e escreve o roteiro; não gera vídeo nem grava nada."""
    tipo = config.tipo_do_dia(data)
    termos = termos_proibidos(deps.arquivo_termos)
    if tipo == "resumo":
        noticias = semana_dada if semana_dada is not None else semana(data, deps.registro, deps.ensaio)
        if len(noticias) >= QTD_ITENS_RESUMO:
            peca = _escrever(roteiro.escrever_resumo, noticias, deps.cliente_modelo, termos)
            return Conteudo("resumo", peca, titulo=peca.artigo_titulo, marca=marca_do_resumo(peca, noticias))
    reprovada = None
    if tipo == "noticia":
        achado = _noticia_do_dia(config.tema_do_dia(data), agora, deps)
        if achado:
            escolha, texto = achado.escolha, achado.texto
            marca = pauta.marcar(escolha.sensivel, escolha.motivo_sensivel, escolha.noticia.titulo, texto)
            try:
                return _conteudo_de(escolha.noticia, texto, "noticia", termos, deps, marca=marca)
            except DiaSemConteudo as erro:
                # Spec 5.1: sem notícia que sirva, entra o perene; a notícia reprovada não encerra o dia.
                reprovada = (escolha.noticia, erro)
    return _perene_ou_reserva(termos, deps, reprovada)


def montar_troca(data: date, agora: datetime, deps) -> Conteudo:
    """A pauta nova do botão "Trocar pauta": o caminho normal do preparo, em que a trocada e as outras recusas já
    ficam de fora. Num dia de notícia sem outra que sirva, o perene entra como reserva, e a prévia diz (de manhã o
    perene desse caso entra em silêncio, mas aqui ela pediu uma notícia)."""
    conteudo = montar_conteudo(data, agora, deps)
    if config.tipo_do_dia(data) == "noticia" and conteudo.tipo == "perene" and not conteudo.reserva:
        return replace(conteudo, reserva=TEXTO_RESERVA_DA_TROCA)
    return conteudo


def _perene_ou_reserva(termos: list[str], deps, reprovada) -> Conteudo:
    """O perene do dia; depois de uma notícia reprovada, é a reserva, com o motivo e a URL dela."""
    recusadas = list(reprovada[1].recusadas) if reprovada else []
    try:
        perene = _conteudo_perene(termos, deps)
    except DiaSemConteudo as erro:
        raise DiaSemConteudo(erro.motivos, recusadas + erro.recusadas) from None
    if not reprovada:
        return perene
    noticia, erro = reprovada
    motivo = TEXTO_RESERVA.format(titulo=noticia.titulo, motivos="; ".join(erro.motivos[:MOTIVOS_NA_RESERVA]))
    log.info("notícia reprovada nas travas; o dia vira perene de reserva")
    return replace(perene, reserva=motivo, recusadas=tuple(recusadas))


def marca_do_resumo(peca: Resumo, noticias: list[dict]) -> pauta.Marca:
    """A pauta do resumo pelos itens que a versão escolheu; o preparo e cada refazimento leem daqui."""
    return pauta.marcar_resumo([n for n in noticias if n["url"] in peca.fontes])


def _conteudo_de(noticia: Noticia, texto: str, tipo: TipoDia, termos: list[str], deps,
                 artigo_url: str | None = None, marca: pauta.Marca = pauta.SEM_MARCA) -> Conteudo:
    try:
        peca = _escrever(roteiro.escrever, noticia, texto, tipo, deps.cliente_modelo, termos=termos)
    except DiaSemConteudo as erro:
        raise DiaSemConteudo(erro.motivos, [noticia.url]) from None
    tema = noticia.tema if tipo == "noticia" else None
    return Conteudo(tipo, peca, tema, noticia.url, noticia.titulo, noticia.veiculo,
                    noticia.publicada_em.isoformat(), texto, artigo_url, marca)


def _escrever(funcao, *argumentos, **nomeados):
    try:
        return funcao(*argumentos, **nomeados)
    except roteiro.RoteiroInvalido as erro:
        raise DiaSemConteudo(erro.motivos) from None


@dataclass(frozen=True)
class _Achado:
    escolha: roteiro.Escolha | None  # None: o modelo disse que nenhuma candidata do tema serve
    texto: str = ""


def _noticia_do_dia(tema: Tema, agora: datetime, deps) -> _Achado | None:
    recusas = 0
    for tentativa in [tema, *[t for t in TEMAS if t != tema]]:
        candidatas = coleta.candidatas(tentativa, agora, deps.registro, deps.baixar)
        achado = _primeira_legivel(candidatas, tentativa, deps)
        if achado and achado.escolha:
            return achado
        recusas += achado is not None
    if recusas == len(TEMAS):
        # O dia vira perene em silêncio; os quatro de uma vez sugere critério da escolha apertado demais.
        log.warning("escolha: nenhuma serve nos quatro temas; o dia vira conteúdo perene")
    return None


def _primeira_legivel(candidatas: list[Noticia], tema: Tema, deps) -> _Achado | None:
    """A primeira candidata escolhida que dá para ler; _Achado sem escolha se nenhuma serve; None se nenhuma lê."""
    restantes = list(candidatas)
    for _ in range(MAX_MATERIAS_ILEGIVEIS):
        if not restantes:
            return None
        escolha = roteiro.escolher(restantes, tema, deps.cliente_modelo)
        if escolha is None:  # nenhuma serve ao gestor: o tema conta como tema sem notícia
            return _Achado(None)
        texto = _texto_da_noticia(escolha.noticia, deps)
        if texto.strip():
            return _Achado(escolha, texto)
        restantes.remove(escolha.noticia)
    return None


def _texto_da_noticia(noticia: Noticia, deps) -> str:
    """"" quando a página não serve (patrocinada, de fornecedor, curta) ou não baixa: tenta a próxima."""
    return _ou_vazio(lambda: coleta.texto_da_noticia(noticia.url, noticia.veiculo, deps.baixar))


def _texto_da_pagina(url: str, deps) -> str:
    return _ou_vazio(lambda: coleta.baixar_texto(url, deps.baixar))


def _ou_vazio(ler) -> str:
    try:
        return ler()
    except Exception:  # matéria fora do ar ou bloqueada
        return ""


# ---------- perene (artigo do blog)

def _conteudo_perene(termos: list[str], deps) -> Conteudo:
    artigo = _proximo_artigo(deps)
    if artigo is None:
        raise DiaSemConteudo(["nenhum artigo do blog disponível para o vídeo perene"])
    texto = _texto_da_pagina(artigo.url, deps)
    if not texto.strip():
        raise DiaSemConteudo([f"não consegui ler o artigo do blog {artigo.url}"])
    return _conteudo_de(artigo, texto, "perene", termos, deps, artigo_url=artigo.url)


def url_da_fila(categoria_resumo: int) -> str:
    """Os posts do blog, sem os resumos de domingo (que ocupariam as vagas da fila e a esvaziariam em semanas)."""
    return (f"{config.URL_BLOG}/wp-json/wp/v2/posts?per_page={POSTS_NA_FILA_DO_BLOG}"
            f"&categories_exclude={categoria_resumo}&_fields=id,link,title,date,categories")


def _proximo_artigo(deps) -> Noticia | None:
    try:
        fila = json.loads(deps.baixar(url_da_fila(deps.categoria_resumo)))
        usados = deps.registro.links_usados() | deps.registro.artigos_fora_da_fila()
        for post in fila:
            if _artigo_disponivel(post, usados, deps.categoria_resumo):
                return _noticia_do_artigo(post)
    except Exception as erro:
        raise DiaSemConteudo([f"não consegui ler a fila do blog ({type(erro).__name__})"]) from None
    return None


def _artigo_disponivel(post: dict, usados: set[str], categoria_resumo: int) -> bool:
    # A consulta já exclui os resumos; conferir aqui de novo é a cinta de segurança caso o WordPress ignore o filtro.
    link = post["link"]
    slug = urlparse(link).path.strip("/").rsplit("/", 1)[-1]
    return (categoria_resumo not in post["categories"] and link not in usados
            and slug not in config.ARTIGOS_JA_EM_VIDEO)


def _noticia_do_artigo(post: dict) -> Noticia:
    publicado = datetime.fromisoformat(post["date"])
    # A REST do WordPress devolve `date` no horário do site, sem fuso.
    publicado = publicado if publicado.tzinfo else publicado.replace(tzinfo=config.FUSO)
    titulo = html.unescape(post["title"]["rendered"])
    return Noticia(post["link"], titulo, "", VEICULO_BLOG, TEMA_DO_BLOG, publicado)


def conteudo_gravado(dia: dict) -> Conteudo | None:
    """O conteúdo que uma tentativa anterior do dia gravou depois de passar nas travas, ou None se não há (ou não
    lê). A nova tentativa retoma do vídeo: refazer escolha e roteiro é o gasto de modelo que o teto de tentativas
    existe para conter. A marca e a reserva voltam do registro, onde foram gravadas junto com o roteiro."""
    try:
        peca = peca_de_json(dia["roteiro"])
    except (KeyError, TypeError, ValueError):
        return None
    return Conteudo(dia["tipo"], peca, dia["tema"], dia["url"], dia["titulo"], dia["veiculo"], dia["publicada_em"],
                    dia["texto_fonte"], dia["artigo_url"], pauta.marca_do_dia(dia), dia["motivo_reserva"])


# ---------- refazimento

def reescrever(data: date, dia: dict, ajuste: str, deps) -> Peca:
    termos = termos_proibidos(deps.arquivo_termos)
    if dia["tipo"] == "resumo":
        return _escrever(roteiro.escrever_resumo, semana(data, deps.registro, deps.ensaio), deps.cliente_modelo,
                         termos, ajuste)
    noticia = Noticia(dia["url"], dia["titulo"], "", dia["veiculo"], dia["tema"] or TEMA_DO_BLOG,
                      datetime.fromisoformat(dia["publicada_em"]))
    return _escrever(roteiro.escrever, noticia, dia["texto_fonte"], dia["tipo"], deps.cliente_modelo,
                     ajuste, termos)


# ---------- vídeo, legendas e prévia

def pasta_da_versao(pasta_dados: Path, data: date, versao: int) -> Path:
    """Uma pasta por vídeo: o primeiro na pasta do dia, os refeitos em v2, v3..., nunca sobrescritos."""
    pasta = pasta_dados / data.isoformat()
    return pasta if versao <= 1 else pasta / f"v{versao}"


def pasta_da_fala(pasta_dados: Path, data: date) -> Path:
    """O cache da fala do dia, fora das pastas de versão: o refazimento reaproveita o bloco já pago."""
    return pasta_da_versao(pasta_dados, data, 1) / audio.PASTA_DA_FALA


def gerar_video(peca: Peca, pasta: Path, deps, categoria: str, fala: Path | None = None) -> VideoGerado:
    """Vídeo, capa (resumo) e áudio. `categoria` escolhe a trilha; a fala vem da própria peça, com cache em `fala`
    (sem ela, ao lado do vídeo). A fala é gerada antes da captura porque a duração de cada cena sai dela."""
    inicio = deps.cronometro()
    plano = audio.planejar(peca, fala or pasta / audio.PASTA_DA_FALA, deps)
    pagina = (video.html_do_resumo(peca, plano.duracoes) if isinstance(peca, Resumo)
              else video.html_do_roteiro(peca, plano.duracoes))
    mp4 = pasta / NOME_VIDEO
    mudo = deps.video.gerar(pagina, audio.destino_da_captura(plano, mp4))
    resultado = audio.aplicar(plano, mudo, mp4, categoria)
    duracao = deps.cronometro() - inicio
    capa = None
    if isinstance(peca, Resumo):
        capa = deps.video.gerar_capa(peca.capa_titulo, ROTULO_CAPA_RESUMO, pasta / NOME_CAPA)
    motivos = deps.video.conferir(mp4, pasta / video.NOME_RELATORIO,
                                  **audio.exigencias_de_conferencia(resultado.modo, resultado.planejada_s))
    return VideoGerado(mp4, capa, duracao, motivos, resultado)


def montar_legendas(peca: Peca, artigo_url: str | None) -> dict:
    return legendas.montar(peca.legenda, peca.hashtags, peca.fontes, artigo_url)


def _veiculos_da_peca(peca: Peca) -> list[str]:
    return [v for v, _ in peca.itens] if isinstance(peca, Resumo) else [peca.veiculo]


def motivos_das_legendas(peca: Peca, artigo_url: str | None) -> tuple[dict, list[str]]:
    try:
        montadas = montar_legendas(peca, artigo_url)
    except ValueError as erro:
        return {}, [str(erro)]
    return montadas, legendas.conferir(montadas, peca.fontes, _veiculos_da_peca(peca))


def texto_da_previa(peca: Peca, artigo_url: str | None, audio_motivo: str | None = None,
                    motivo_sensivel: str | None = None, motivo_reserva: str | None = None) -> str:
    """A legenda que vai ao TikTok e ao Instagram (já com as linhas "Fonte:"); no domingo, o artigo.
    Pauta sensível (motivo presente) abre a prévia: é a única que não publica em silêncio. O perene de reserva diz
    por que a notícia ficou de fora. Se o áudio caiu de degrau, a dona fica sabendo aqui, antes de aprovar."""
    texto = montar_legendas(peca, artigo_url)["tiktok"]
    if motivo_reserva:
        texto = f"{motivo_reserva}\n\n{texto}"
    if motivo_sensivel:
        texto = f"{TEXTO_PAUTA_SENSIVEL}\nMotivo: {motivo_sensivel}\n\n{texto}"
    if isinstance(peca, Resumo):
        texto += f"\n\nArtigo: {peca.artigo_titulo}\n{peca.artigo_descricao}"
    if audio_motivo:
        texto += f"\n\nÁudio: {audio_motivo}"
    return texto


# ---------- semana, termos e serialização

def semana(domingo: date, registro, ensaio: bool = False) -> list[dict]:
    """As notícias publicadas de segunda a sexta (no ensaio, as ensaiadas), no formato que o resumo espera, uma por
    matéria: o ensaio não marca matéria como usada e pode repeti-la na semana."""
    unicas = {}
    for n in registro.noticias_da_semana(domingo, com_ensaiados=ensaio):
        unicas.setdefault(n["url"], {"url": n["url"], "titulo": n["titulo"], "veiculo": n["veiculo"],
                                     "texto": n["texto_fonte"] or "", "sensivel": n["sensivel"],
                                     "motivo_sensivel": n["motivo_sensivel"]})
    return list(unicas.values())


def termos_proibidos(arquivo: Path) -> list[str]:
    """Uma expressão por linha; o arquivo fica fora do git e pode não existir."""
    try:
        linhas = arquivo.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    return [linha.strip() for linha in linhas if linha.strip()]


def peca_em_json(peca: Peca) -> str:
    classe = "resumo" if isinstance(peca, Resumo) else "roteiro"
    return json.dumps({"classe": classe, **asdict(peca)}, ensure_ascii=False)


def peca_de_json(texto: str) -> Peca:
    dados = json.loads(texto)
    if dados.pop("classe") == "resumo":
        return Resumo(**{**dados, "itens": [tuple(i) for i in dados["itens"]]})
    return Roteiro(**{**dados, "impacto_itens": [tuple(i) for i in dados["impacto_itens"]]})


# ---------- amostra (python -m rotina amostra)

def _semana_da_pasta(domingo: date, pasta: Path) -> list[dict]:
    """As noticia.json da pasta que a produção contaria: segunda a sexta daquela semana, só notícia
    (o artigo perene de um dia útil ou o sábado não entram, como em registro.noticias_da_semana)."""
    segunda = domingo - timedelta(days=6)
    semana_util = {(segunda + timedelta(days=i)).isoformat() for i in range(5)}
    escolhidas = []
    for arquivo in sorted(pasta.glob("*/noticia.json")):
        noticia = json.loads(arquivo.read_text(encoding="utf-8"))
        tipo = noticia.get("tipo") or config.tipo_do_dia(date.fromisoformat(arquivo.parent.name))
        if arquivo.parent.name in semana_util and tipo == "noticia":
            escolhidas.append(noticia)
    return escolhidas


class _RegistroDaAmostra:
    """O registro real, mais os links das datas anteriores do lote como usados. A amostra não grava no registro;
    sem isto o lote repetia matéria entre datas. A regra de exclusão continua em coleta e no perene.
    Só as leituras que a montagem do conteúdo faz: qualquer outra (inclusive gravar) falha alto."""

    def __init__(self, registro, usados: set[str]):
        self._registro, self._usados = registro, usados

    def url_indisponivel(self, url: str, hoje: date) -> bool:
        return url in self._usados or self._registro.url_indisponivel(url, hoje)

    def links_usados(self) -> set[str]:
        return self._registro.links_usados() | self._usados

    def artigos_fora_da_fila(self) -> set[str]:
        return self._registro.artigos_fora_da_fila()

    def noticias_da_semana(self, domingo: date, com_ensaiados: bool = False) -> list[dict]:
        return self._registro.noticias_da_semana(domingo, com_ensaiados)


def registro_da_amostra(registro, data: date, pasta: Path) -> _RegistroDaAmostra:
    usados = {json.loads(arquivo.read_text(encoding="utf-8"))["url"] for arquivo in pasta.glob("*/noticia.json")
              if arquivo.parent.name < data.isoformat()}
    return _RegistroDaAmostra(registro, usados)


def amostra(data: date, deps, pasta: Path) -> list[str]:
    """Gera roteiro, vídeo, capa (domingo) e as legendas numa pasta, sem Telegram e sem publicar.
    O domingo usa as notícias do registro ou, se faltarem, as noticia.json das amostras da pasta."""
    destino = pasta / data.isoformat()
    gravador = chamadas.GravadorDeChamadas(deps.cliente_modelo, deps.cronometro)
    deps = replace(deps, registro=registro_da_amostra(deps.registro, data, pasta), cliente_modelo=gravador)
    noticias = None
    if config.tipo_do_dia(data) == "resumo" and len(semana(data, deps.registro, deps.ensaio)) < QTD_ITENS_RESUMO:
        noticias = _semana_da_pasta(data, pasta)
    try:
        conteudo = montar_conteudo(data, deps.relogio(), deps, semana_dada=noticias)
    finally:
        gravador.gravar(destino / NOME_CHAMADAS)  # também quando o dia reprova: é aí que a causa importa
    gerado = gerar_video(conteudo.peca, destino, deps, config.categoria_da_trilha(conteudo.tipo, conteudo.tema))
    montadas, motivos = motivos_das_legendas(conteudo.peca, conteudo.artigo_url)
    (destino / "roteiro.json").write_text(peca_em_json(conteudo.peca), encoding="utf-8")
    for rede, texto in montadas.items():
        (destino / f"legenda-{rede}.txt").write_text(texto, encoding="utf-8")
    marca = {"sensivel": conteudo.marca.sensivel, "motivo_sensivel": conteudo.marca.motivo}
    _gravar_json(destino / NOME_PAUTA, marca)
    if conteudo.url:
        # Com a marca: o domingo da amostra herda dos itens da semana, como herda do registro na produção.
        _gravar_json(destino / "noticia.json", {"url": conteudo.url, "titulo": conteudo.titulo,
                                               "veiculo": conteudo.veiculo, "texto": conteudo.texto_fonte,
                                               "tipo": conteudo.tipo, **marca})
    return gerado.motivos + motivos


def _gravar_json(arquivo: Path, dados: dict) -> None:
    arquivo.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")

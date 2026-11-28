"""Publica o dia: repete as travas, publica o artigo de domingo, hospeda o vídeo e chama o Buffer uma vez.
Consome o registro do dia, preparo (peça, legendas, semana), travas, artigo_do_blog (o artigo com as fontes) e deps
(video, artigo, hospedagem, buffer).
Expõe Desfecho, NOMES_DAS_REDES, publicar, texto_do_resultado, mensagem_do_dia, artigo_do_dia,
conferir_publicacao e as ações ACAO_*.
Nenhuma publicação é repetida automaticamente.
"""
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import get_args

import audio
import config
from artigo_do_blog import artigo_completo
import preparo
import roteiro
import video
from aprovacao import FIM_DA_JANELA_DO_CORTE, PublicacaoFalhou, PublicacaoOk
from modelos import Rede, Resumo
from publicadores import ArtigoFalhou, HospedagemFalhou, PublicacaoParcial
from travas import conferir_resumo, conferir_roteiro, copia_vale_no_dia

log = logging.getLogger(__name__)

SLUG_RESUMO = "resumo-da-semana-{data}"
MOTIVO_JA_TENTADA = "a publicação de hoje já tinha sido tentada; não repito. Confira no Buffer o que saiu"
MOTIVO_TRAVAS = "as travas antes de publicar reprovaram: {motivos}"
MOTIVO_ARTIGO_FALHOU = "o artigo do blog não foi publicado ({motivo}); o vídeo não sai sem ele"
MOTIVO_FORA_DA_JANELA = (f"passou das {config.hora_em_texto(FIM_DA_JANELA_DO_CORTE)} antes de começar a publicar "
                         "{etapa}; nada saiu nas redes")
MOTIVO_ARTIGO_FORA_DO_AR = "o artigo foi publicado, mas a página não respondeu ({link}); o vídeo não sai sem ele"
TEXTO_CONFERENCIA = "Conferência da publicação de {data}:\n{linhas}"
# Nome de cada Rede na mensagem à dona; um teste garante que toda Rede tem nome.
NOMES_DAS_REDES: dict[Rede, str] = {"tiktok": "TikTok", "instagram": "Instagram", "facebook": "Facebook"}
_ORDEM_DAS_REDES: tuple[Rede, ...] = get_args(Rede)
# Ações com efeito externo, gravadas em acao_em_curso antes da chamada e limpas depois do resultado.
ACAO_ARTIGO, ACAO_HOSPEDAGEM, ACAO_BUFFER = "artigo", "hospedagem", "buffer"


@dataclass(frozen=True)
class Desfecho:
    """O que o orquestrador aplica: um evento para a aprovação e, se houver, um aviso à dona."""
    evento: object | None
    aviso: str | None = None
    por_email: bool = False


def publicar(data: date, agora: datetime, deps) -> Desfecho:
    registro = deps.registro
    dia = registro.dia(data)
    if dia["publicacao_tentada_em"]:
        # Nunca baixa a marca: a tentativa anterior pode ter posto o vídeo no ar.
        talvez = max(dia["talvez_no_ar"] or 0, int(not deps.ensaio))
        deps.registro.gravar_dia(data, talvez_no_ar=talvez)
        return _falhou(data, deps, MOTIVO_JA_TENTADA)
    peca = preparo.peca_de_json(dia["roteiro"])
    motivos = _travas(data, dia, peca, deps)
    # No domingo a legenda do Facebook leva o link do artigo; o endereço previsto vem do slug, e a
    # legenda é conferida ANTES de o artigo existir, para nunca deixar artigo no ar sem o vídeo.
    artigo_url = url_prevista_do_artigo(data) if isinstance(peca, Resumo) else dia["artigo_url"]
    legendas, motivos_legenda = preparo.motivos_das_legendas(peca, artigo_url)
    motivos += motivos_legenda
    if motivos:
        return _falhou(data, deps, MOTIVO_TRAVAS.format(motivos="; ".join(motivos)))
    if isinstance(peca, Resumo):
        if _fora_da_janela(deps):
            return _falhou(data, deps, MOTIVO_FORA_DA_JANELA.format(etapa="o artigo"))
        link, motivo = _publicar_artigo(data, dia, peca, deps)
        if not motivo and link != artigo_url:
            legendas, motivos = preparo.motivos_das_legendas(peca, link)
            motivo = MOTIVO_TRAVAS.format(motivos="; ".join(motivos)) if motivos else None
        if motivo:
            return _falhou(data, deps, motivo)
    video_url, motivo = _hospedar(data, dia, deps)
    if motivo:
        return _falhou(data, deps, motivo)
    if _fora_da_janela(deps):
        etapa = "o vídeo (o artigo do blog já foi publicado)" if isinstance(peca, Resumo) else "o vídeo"
        return _falhou(data, deps, MOTIVO_FORA_DA_JANELA.format(etapa=etapa))
    return _publicar_no_buffer(data, agora, video_url, legendas, deps)


def _fora_da_janela(deps) -> bool:
    """Pelo relógio real, não pelo início do passo: travas, artigo e hospedagem levam minutos, e a janela do corte
    vale para o começo de cada publicação."""
    return deps.relogio().astimezone(config.FUSO).time() >= FIM_DA_JANELA_DO_CORTE


def url_prevista_do_artigo(data: date) -> str:
    return f"{config.URL_BLOG}/{_slug(data)}/"


def _slug(data: date) -> str:
    return SLUG_RESUMO.format(data=data.isoformat())


def _falhou(data: date, deps, motivo: str) -> Desfecho:
    deps.registro.gravar_dia(data, detalhe=motivo)
    return Desfecho(PublicacaoFalhou(motivo))


def _anunciar(data: date, acao: str, deps) -> None:
    log.info("%s: %s começando", data, acao)
    deps.registro.gravar_dia(data, acao_em_curso=acao)


def _concluir(data: date, deps, **resultado) -> None:
    deps.registro.gravar_dia(data, acao_em_curso=None, **resultado)


def _motivo_de(erro: Exception) -> str:
    # Mensagem só das exceções nossas, que já nascem sem segredo; das outras, só o tipo.
    if isinstance(erro, (ArtigoFalhou, HospedagemFalhou)):
        return erro.motivo
    if isinstance(erro, ValueError):
        return str(erro)
    return f"erro inesperado ({type(erro).__name__})"


# ---------- travas

def _travas(data: date, dia: dict, peca, deps) -> list[str]:
    """Repete, na hora de publicar, as conferências do vídeo (com as exigências de áudio que o preparo usou, lidas
    do registro) e do conteúdo (spec 5.5)."""
    mp4 = Path(dia["video"])
    try:
        exigencias = audio.exigencias_de_conferencia(dia.get("audio_modo"), dia.get("video_planejado_s"),
                                                     dia.get("video_final_s"))
        motivos = deps.video.conferir(mp4, mp4.parent / video.NOME_RELATORIO, **exigencias)
        termos = preparo.termos_proibidos(deps.arquivo_termos)
        if isinstance(peca, Resumo):
            noticias = preparo.semana(data, deps.registro, deps.ensaio)
            return motivos + conferir_resumo(peca, roteiro.textos_da_semana(noticias), termos, noticias=noticias)
        return motivos + conferir_roteiro(peca, dia["texto_fonte"], {dia["veiculo"]}, termos,
                                          checar_copia=copia_vale_no_dia(dia["tipo"]))
    except Exception as erro:  # conferência que não roda reprova: sem prova, não publica
        return [f"não consegui conferir ({type(erro).__name__})"]


# ---------- artigo, hospedagem e Buffer

def _publicar_artigo(data: date, dia: dict, peca: Resumo, deps) -> tuple[str | None, str | None]:
    _anunciar(data, ACAO_ARTIGO, deps)
    try:
        link = deps.artigo.publicar(peca.artigo_titulo, peca.artigo_descricao, artigo_completo(peca),
                                    Path(dia["capa"]), _slug(data),
                                    rascunho=deps.ensaio)
    except Exception as erro:
        _concluir(data, deps)
        return None, MOTIVO_ARTIGO_FALHOU.format(motivo=_motivo_de(erro))
    _concluir(data, deps, artigo_url=link)
    # Rascunho não é público: no ensaio a conferência da página não teria como passar.
    if not deps.ensaio and not deps.artigo.responde(link, peca.artigo_titulo):
        return link, MOTIVO_ARTIGO_FORA_DO_AR.format(link=link)
    return link, None


def _hospedar(data: date, dia: dict, deps) -> tuple[str | None, str | None]:
    _anunciar(data, ACAO_HOSPEDAGEM, deps)
    try:
        video_url = deps.hospedagem.enviar(Path(dia["video"]), data.isoformat())
    except Exception as erro:
        _concluir(data, deps)
        return None, f"a hospedagem do vídeo falhou: {_motivo_de(erro)}"
    _concluir(data, deps, video_url=video_url)
    return video_url, None


def _publicar_no_buffer(data: date, agora: datetime, video_url: str, legendas: dict, deps) -> Desfecho:
    log.info("%s: buffer começando", data)
    # A marca de tentativa é gravada antes da chamada e nunca apagada: impede segunda chamada no dia.
    deps.registro.gravar_dia(data, acao_em_curso=ACAO_BUFFER, publicacao_tentada_em=agora.isoformat())
    try:
        feitas, falhas, incertas = deps.buffer.publicar(video_url, legendas, {}, ensaio=deps.ensaio,
                                                        agora=agora), {}, {}
    except PublicacaoParcial as parcial:
        feitas, falhas, incertas = parcial.feitas, parcial.falhas, parcial.incertas
    except Exception as erro:  # sem resposta confiável: qualquer rede pode ter recebido o post
        feitas, falhas, incertas = {}, {}, {rede: _motivo_de(erro) for rede in legendas}
    _concluir(data, deps, redes_feitas=json.dumps(feitas), redes_recusadas=json.dumps(falhas),
              redes_incertas=json.dumps(incertas),
              talvez_no_ar=int(bool(feitas or incertas) and not deps.ensaio))
    texto = texto_do_resultado(feitas, falhas, incertas, deps.ensaio,
                               artigo_do_dia(deps.registro.dia(data), deps.ensaio))
    if feitas:
        return Desfecho(PublicacaoOk(), texto)
    return _falhou(data, deps, texto)


def artigo_do_dia(dia: dict, ensaio: bool) -> str | None:
    """O endereço do artigo de domingo, que vai na mensagem de depois de publicar. No ensaio é rascunho: não vai."""
    return dia["artigo_url"] if dia["tipo"] == "resumo" and not ensaio else None


def mensagem_do_dia(dia: dict, ensaio: bool) -> str:
    """A mesma mensagem de depois de publicar, remontada com o que o registro guardou (retomada)."""
    return texto_do_resultado(json.loads(dia["redes_feitas"] or "{}"), json.loads(dia["redes_recusadas"] or "{}"),
                              json.loads(dia["redes_incertas"] or "{}"), ensaio, artigo_do_dia(dia, ensaio))


def _nomes(redes) -> str:
    # Rede desconhecida não some calada: index() e o dicionário de nomes levantam erro.
    ordenadas = [NOMES_DAS_REDES[r] for r in sorted(redes, key=_ORDEM_DAS_REDES.index)]
    return ordenadas[0] if len(ordenadas) == 1 else f"{', '.join(ordenadas[:-1])} e {ordenadas[-1]}"


def texto_do_resultado(feitas: dict, falhas: dict, incertas: dict, ensaio: bool,
                       artigo_url: str | None = None) -> str:
    """A mensagem única de depois de publicar, em todos os casos: tudo certo, parcial, nada saiu, ensaio."""
    if ensaio:
        linhas = ["Ensaio: nada foi ao ar."]
        if feitas:
            linhas.append(f"O Buffer aceitou o rascunho (apagado em seguida) no {_nomes(feitas)}.")
    else:
        linhas = [f"Publicado no {_nomes(feitas)}." if feitas else "Não saiu em nenhuma rede."]
    linhas += [f"Recusado no {_nomes([rede])}: {motivo}." for rede, motivo in sorted(falhas.items())]
    linhas += [f"Incerto no {_nomes([rede])} ({motivo}): confira no Buffer se saiu."
               for rede, motivo in sorted(incertas.items())]
    if artigo_url:
        linhas.append(f"Artigo: {artigo_url}")
    return "\n".join(linhas)


# ---------- conferência assíncrona

def conferir_publicacao(data: date, agora: datetime, deps) -> str | None:
    """Uma vez por dia, alguns minutos depois de publicar, pergunta ao Buffer se alguma rede recusou depois."""
    dia = deps.registro.dia(data)
    if not dia or dia["estado"] != "PUBLICADO" or dia["conferido_em"] or not dia["publicado_em"]:
        return None
    prazo = datetime.fromisoformat(dia["publicado_em"]) + timedelta(minutes=config.MINUTOS_PARA_CONFERIR_PUBLICACAO)
    if agora < prazo:
        return None
    # Marca antes de consultar: um reinício no meio não gera segunda conferência.
    deps.registro.gravar_dia(data, conferido_em=agora.isoformat())
    problemas = [p for rede, post_id in sorted(json.loads(dia["redes_feitas"] or "{}").items())
                 if (p := _problema_da_rede(rede, post_id, deps))]
    if not problemas:
        return None
    return TEXTO_CONFERENCIA.format(data=data.isoformat(), linhas="\n".join(problemas))


def _problema_da_rede(rede: str, post_id: str, deps) -> str | None:
    try:
        status, erro = deps.buffer.estado(post_id)
    except Exception:
        return f"{rede}: não consegui conferir; confira no Buffer."
    if status == "error" or erro:
        return f"{rede} recusou depois de aceitar: {erro or 'sem mensagem'}."
    return None

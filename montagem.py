"""Grava o conteúdo do dia no registro: o preparo da manhã, o vídeo de cada refazimento e a pauta de cada troca.
Consome preparo (conteúdo, vídeo, legendas), pauta e o registro e o cliente do modelo das deps (grava também as
recusas do preparo); não fala com a dona.
Expõe preparar, novo_video, nova_pauta (troca de pauta), gravar_video e contando_tokens (custo por dia).
"""
import logging
from contextlib import contextmanager
from datetime import date, datetime

import config
import pauta
import preparo
from aprovacao import RefeitoOk, RefeitoReprovado
from modelos import Resumo, causa_da_falha, descrever_erro
from registro import RECUSA_REPROVADO

log = logging.getLogger("rotina")


@contextmanager
def contando_tokens(data: date, deps):
    """Soma ao dia os tokens que o cliente do modelo gastou dentro do bloco, mesmo se ele falhar."""
    inicio = deps.cliente_modelo.tokens_usados
    try:
        yield
    finally:
        anteriores = deps.registro.dia(data)["tokens"] or 0
        deps.registro.gravar_dia(data, tokens=anteriores + deps.cliente_modelo.tokens_usados - inicio)


def preparar(data: date, deps, agora: datetime | None = None) -> None:
    """Monta o conteúdo do dia, gera e confere o vídeo e grava tudo; DiaSemConteudo diz por que não deu. O que as
    travas reprovaram fica registrado como recusa, para não voltar nos dias seguintes."""
    dia = deps.registro.dia(data) or {}
    versao = (dia.get("versao") or 0) + 1
    gravado = preparo.conteudo_gravado(dia)
    # Com o conteúdo já gravado vale o tipo dele (a reserva é perene num dia de notícia), não o da agenda.
    tipo = gravado.tipo if gravado else config.tipo_do_dia(data)
    deps.registro.gravar_dia(data, estado="PREPARANDO", versao=versao, tipo=tipo)
    try:
        with contando_tokens(data, deps):
            conteudo = gravado or preparo.montar_conteudo(data, agora or deps.relogio(), deps)
        _recusar(data, conteudo.recusadas, deps)
        _gravar_conteudo(data, versao, conteudo, deps)
    except preparo.DiaSemConteudo as erro:
        _recusar(data, erro.recusadas, deps)
        raise


def _recusar(data: date, urls, deps) -> None:
    for url in urls:
        deps.registro.recusar(url, data, RECUSA_REPROVADO)


def _gravar_conteudo(data: date, versao: int, conteudo: preparo.Conteudo, deps) -> None:
    deps.registro.gravar_dia(
        data, tipo=conteudo.tipo, tema=conteudo.tema, url=conteudo.url, titulo=conteudo.titulo,
        veiculo=conteudo.veiculo, publicada_em=conteudo.publicada_em, texto_fonte=conteudo.texto_fonte,
        artigo_url=conteudo.artigo_url, roteiro=preparo.peca_em_json(conteudo.peca), video_enviado=0,
        sensivel=int(conteudo.marca.sensivel), motivo_sensivel=conteudo.marca.motivo,
        motivo_reserva=conteudo.reserva)
    gerado = _gerar_video(data, versao, conteudo.peca, conteudo.tipo, conteudo.tema, deps)
    gravar_video(data, versao, gerado, deps)
    motivos = gerado.motivos + preparo.motivos_das_legendas(conteudo.peca, conteudo.artigo_url)[1]
    if motivos:
        raise preparo.DiaSemConteudo(motivos, [conteudo.url] if conteudo.url else [])


def _gerar_video(data: date, versao: int, peca, tipo: str, tema: str | None, deps) -> preparo.VideoGerado:
    """O vídeo da versão na pasta dela, com a trilha do dia e a fala do cache do dia."""
    return preparo.gerar_video(peca, preparo.pasta_da_versao(deps.pasta_dados, data, versao), deps,
                               config.categoria_da_trilha(tipo, tema), preparo.pasta_da_fala(deps.pasta_dados, data))


def gravar_video(data: date, versao: int, gerado: preparo.VideoGerado, deps) -> None:
    """Grava o vídeo da versão. Tempo de geração e caracteres cobrados somam ao longo dos refazimentos
    (o custo é do dia); modo, motivo, duração final e planejada são os da versão que vale."""
    anterior = deps.registro.dia(data)
    deps.registro.gravar_dia(
        data, versao=versao, video=str(gerado.mp4), capa=str(gerado.capa) if gerado.capa else None,
        duracao_video_s=(anterior["duracao_video_s"] or 0.0) + gerado.duracao_s,
        audio_modo=gerado.audio.modo, audio_motivo=gerado.audio.motivo,
        audio_caracteres=(anterior["audio_caracteres"] or 0) + gerado.audio.caracteres,
        video_final_s=gerado.audio.duracao_s, video_planejado_s=gerado.audio.planejada_s)


def nova_pauta(data: date, deps):
    """Troca de pauta: um preparo completo numa pasta de versão nova, com a marca sensível calculada do zero para a
    pauta nova (a regra "só sobe" é de refazer a mesma pauta). A recusa da trocada já foi gravada pelo orquestrador.
    Um erro passageiro repete até config.TENTATIVAS_DA_TROCA, com o roteiro já escrito (sem chamar o modelo de novo)
    e sem mexer no contador do preparo; conteúdo reprovado não repete. Devolve o evento da máquina."""
    versao = (deps.registro.dia(data)["versao"] or 1) + 1
    conteudo = None
    for tentativa in range(1, config.TENTATIVAS_DA_TROCA + 1):
        try:
            conteudo = conteudo or _pauta_da_troca(data, deps)
            _gravar_conteudo(data, versao, conteudo, deps)
            return RefeitoOk()
        except preparo.DiaSemConteudo as erro:
            _recusar(data, erro.recusadas, deps)
            return _troca_reprovada(data, erro.motivos, deps)
        except Exception as erro:
            log.warning("%s: troca de pauta falhou (tentativa %d): %s", data, tentativa, descrever_erro(erro))
            motivos = [causa_da_falha(erro)]
    return _troca_reprovada(data, motivos, deps)


def _pauta_da_troca(data: date, deps) -> preparo.Conteudo:
    conteudo = preparo.montar_troca(data, deps.relogio(), deps)
    _recusar(data, conteudo.recusadas, deps)
    return conteudo


def _troca_reprovada(data: date, motivos: list[str], deps) -> RefeitoReprovado:
    deps.registro.gravar_dia(data, detalhe="; ".join(motivos))
    return RefeitoReprovado(motivos)


def novo_video(data: date, ajuste: str, deps):
    """Refaz roteiro e vídeo numa pasta de versão nova; devolve o evento da máquina (RefeitoOk/Reprovado)."""
    dia = deps.registro.dia(data)
    versao = (dia["versao"] or 1) + 1
    try:
        peca = preparo.reescrever(data, dia, ajuste, deps)
        gerado = _gerar_video(data, versao, peca, dia["tipo"], dia["tema"], deps)
        gravar_video(data, versao, gerado, deps)
        motivos = gerado.motivos + preparo.motivos_das_legendas(peca, dia["artigo_url"])[1]
    except preparo.DiaSemConteudo as erro:
        motivos = erro.motivos
    except Exception as erro:
        log.warning("%s: refazimento falhou: %s", data, descrever_erro(erro))
        motivos = [causa_da_falha(erro)]
    if motivos:
        deps.registro.gravar_dia(data, detalhe="; ".join(motivos))
        return RefeitoReprovado(motivos)
    # A marca vai junto com o roteiro: a prévia e a máquina leem as duas do registro, nunca uma sem a outra.
    marca = _marca_da_versao(data, dia, peca, deps)
    deps.registro.gravar_dia(data, roteiro=preparo.peca_em_json(peca), video_enviado=0,
                             sensivel=int(marca.sensivel), motivo_sensivel=marca.motivo)
    return RefeitoOk()


def _marca_da_versao(data: date, dia: dict, peca, deps) -> pauta.Marca:
    """O resumo refeito pode trocar de itens e ganhar um sensível: recalcula sobre os itens da versão, e a marca só
    sobe. A notícia refeita é a mesma matéria (preparo.reescrever relê url e texto do dia): a marca fica."""
    anterior = pauta.marca_do_dia(dia)
    if not isinstance(peca, Resumo):
        return anterior
    return pauta.subir(anterior, preparo.marca_do_resumo(peca, preparo.semana(data, deps.registro, deps.ensaio)))

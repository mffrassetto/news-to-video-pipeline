"""Linha de comando da rotina e montagem das dependências reais a partir do ambiente.
Consome rotina (laço e Deps), preparo (amostra), partida (o que falta para subir), os clientes reais e o ambiente.
Expõe construir_deps, usar_pasta_temporaria e main: `python -m rotina servir | amostra AAAA-MM-DD [--pasta DIR] | despausar`.
"""
import argparse
import logging
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

import avisos
import coleta
import config
import narracao
import partida
import preparo
import telegram as telegram_mod
import video as video_mod
from modelos import FalhaPrevista
from registro import abrir
from rotina import ARQUIVO_TERMOS, RAIZ, Deps, RotinaJaRodando, despausar, servir

log = logging.getLogger("rotina")

PASTA_DADOS = config.pasta_de_dados()
CAMINHO_REGISTRO = PASTA_DADOS / "registro.db"
PASTA_AMOSTRAS = RAIZ / "amostras"

_HORA = config.hora_em_texto
# A regra de aprovação dita à dona; os horários vêm de config, como nas mensagens do Telegram.
AJUDA_SERVIR = (
    f"Às {_HORA(config.HORA_PREVIA)} a prévia chega no Telegram com três botões: Aprovar, Trocar pauta e Vetar. "
    f"Em dia comum, o silêncio publica às {_HORA(config.HORA_PUBLICACAO)}; Vetar impede, e um texto pede ajuste. "
    "Trocar pauta descarta a notícia e manda outra prévia, com outra notícia (sem outra, um artigo do blog de "
    f"reserva), no máximo {config.MAX_TROCAS_DE_PAUTA} vezes por dia; a nova sai em silêncio "
    f"{config.MINUTOS_DE_ESPERA_APOS_REFAZER} minutos depois de chegar, nunca antes das "
    f"{_HORA(config.HORA_PUBLICACAO)}; se esses minutos passarem das {_HORA(config.HORA_CORTE_PUBLICACAO)}, só sai "
    f"com o seu Aprovar. No domingo (resumo da semana) não há esse botão. Pauta sensível (quando "
    f"{config.DEFINICAO_PAUTA_SENSIVEL}) só publica com o seu Aprovar: aprovada antes das "
    f"{_HORA(config.HORA_PUBLICACAO)}, sai às "
    f"{_HORA(config.HORA_PUBLICACAO)}; entre {_HORA(config.HORA_PUBLICACAO)} e "
    f"{_HORA(config.HORA_CORTE_PUBLICACAO)}, sai na hora; sem Aprovar até as {_HORA(config.HORA_CORTE_PUBLICACAO)}, "
    "o dia fica sem post. Prévia sensível refeita ou trocada precisa de novo Aprovar. Lembretes às "
    + " e às ".join(_HORA(h) for h in config.HORAS_DOS_LEMBRETES) + "."
)


def construir_deps(para_publicar: bool = True) -> Deps:
    """Dependências reais, lidas do ambiente. Sem `para_publicar`, só o que a amostra usa."""
    from publicadores import Buffer, Hospedagem, WordPress
    from roteiro import ClienteAnthropic

    ambiente = config.ambiente
    externas = dict(telegram=None, email=None, buffer=None, artigo=None, hospedagem=None, chat_id=0)
    if para_publicar:
        chat_id = int(ambiente("TELEGRAM_CHAT_ID"))
        externas = dict(
            telegram=telegram_mod.Cliente(ambiente("TELEGRAM_TOKEN"), chat_id),
            email=avisos.Resend(ambiente("RESEND_API_KEY")),
            buffer=Buffer(ambiente("BUFFER_TOKEN"), config.CANAIS_BUFFER),
            artigo=WordPress(config.URL_BLOG, ambiente("WP_USUARIO"), ambiente("WP_SENHA_APP"),
                             int(ambiente("WP_CATEGORIA_RESUMO"))),
            hospedagem=Hospedagem(ambiente("R2_ACCOUNT_ID"), ambiente("R2_ACCESS_KEY_ID"),
                                  ambiente("R2_SECRET_ACCESS_KEY"), ambiente("R2_BUCKET"),
                                  ambiente("R2_URL_PUBLICA")),
            chat_id=chat_id,
        )
    chave_da_fala = os.environ.get("ELEVENLABS_API_KEY")
    # Ensaio por padrão: só ENSAIO=0, escrito de propósito, publica de verdade. O registro lê a mesma decisão.
    ensaio = os.environ.get("ENSAIO", "1") != "0"
    return Deps(
        registro=abrir(CAMINHO_REGISTRO, ensaio), cliente_modelo=ClienteAnthropic(), baixar=coleta.baixar,
        video=video_mod, pasta_dados=PASTA_DADOS, categoria_resumo=int(ambiente("WP_CATEGORIA_RESUMO")),
        ensaio=ensaio, audio_ligado=config.audio_ligado(),
        narrador=narracao.ClienteElevenLabs(chave_da_fala) if chave_da_fala else None, **externas,
    )


def usar_pasta_temporaria(pasta_dados: Path) -> None:
    """Os temporários (quadros do vídeo, perfil do Chrome) vão para `<dados>/tmp`, apagada a cada partida: no contêiner
    eles não enchem a camada gravável nem sobram de um processo que morreu no meio. TMPDIR é herdado pelo node e pelo
    Chrome."""
    pasta = pasta_dados / "tmp"
    shutil.rmtree(pasta, ignore_errors=True)
    pasta.mkdir(parents=True)
    os.environ["TMPDIR"] = str(pasta)
    tempfile.tempdir = str(pasta)


def _analisador() -> argparse.ArgumentParser:
    analisador = argparse.ArgumentParser(prog="python -m rotina")
    comandos = analisador.add_subparsers(dest="comando", required=True)
    comandos.add_parser("servir", help="roda o laço do dia", description=AJUDA_SERVIR)
    amostra_ = comandos.add_parser("amostra", help="gera vídeo e legendas numa pasta, sem publicar")
    amostra_.add_argument("data", type=date.fromisoformat)
    amostra_.add_argument("--pasta", type=Path, default=PASTA_AMOSTRAS)
    comandos.add_parser("despausar", help="tira a pausa automática da rotina")
    return analisador


def _falhar(linhas: list[str]) -> None:
    print("\n".join(linhas), file=sys.stderr)
    sys.exit(1)


def conferir_partida(variaveis: tuple[str, ...]) -> list[str]:
    return partida.conferir(variaveis, ARQUIVO_TERMOS, config.audio_ligado())


def _parar_se_faltar(variaveis: tuple[str, ...]) -> None:
    """Antes de montar as deps: faltando arquivo, programa ou variável, nada roda e a mensagem diz o que falta."""
    problemas = conferir_partida(variaveis)
    if problemas:
        _falhar(["A rotina não sobe; falta o seguinte:"] + [f"  - {problema}" for problema in problemas])


def _rodar_amostra(argumentos) -> None:
    _parar_se_faltar(config.VARIAVEIS_DA_AMOSTRA)
    try:
        motivos = preparo.amostra(argumentos.data, construir_deps(para_publicar=False), argumentos.pasta)
    except preparo.DiaSemConteudo as erro:
        # Falha prevista (o modelo não passou nas travas): mensagem para a pessoa, sem traceback.
        _falhar([f"Amostra de {argumentos.data}: sem conteúdo aprovado nas travas."]
                + [f"  - {motivo}" for motivo in erro.motivos])
    except FalhaPrevista as erro:  # variável de ambiente ausente, Chrome ou captura que falhou
        _falhar([f"Amostra de {argumentos.data}: {erro}"])
    log.info("amostra pronta; %d motivo(s) de reprovação", len(motivos))
    for motivo in motivos:
        log.info("reprovação: %s", motivo)


def main(argv: list[str] | None = None) -> None:
    argumentos = _analisador().parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if argumentos.comando == "despausar":
        despausar(abrir(CAMINHO_REGISTRO))
    elif argumentos.comando == "amostra":
        _rodar_amostra(argumentos)
    else:
        _parar_se_faltar(config.VARIAVEIS_DO_SERVIR)
        usar_pasta_temporaria(PASTA_DADOS)
        try:
            servir(construir_deps())
        except RotinaJaRodando as erro:
            sys.exit(str(erro))

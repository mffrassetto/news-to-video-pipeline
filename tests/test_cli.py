"""Testa o comando `amostra` da linha de comando: erro previsto vira mensagem clara e código 1.
Consome cli.py com construir_deps e preparo.amostra trocados por falsos; sem rede, sem vídeo.
"""
import tempfile

import pytest

import cli
import config
from modelos import FalhaPrevista
from preparo import DiaSemConteudo


@pytest.fixture
def sem_dependencias(monkeypatch):
    monkeypatch.setattr(cli, "construir_deps", lambda para_publicar=True: object())
    monkeypatch.setattr(cli, "conferir_partida", lambda variaveis: [])


def amostra_que_levanta(erro):
    def falsa(*argumentos):
        raise erro
    return falsa


def test_dia_sem_conteudo_termina_com_mensagem_em_portugues_e_codigo_1(
        monkeypatch, sem_dependencias, capsys):
    monkeypatch.setattr(cli.preparo, "amostra", amostra_que_levanta(
        DiaSemConteudo(["fato_texto: 162 caracteres, limite 150", "rotulo: 32 caracteres, limite 28"])))
    with pytest.raises(SystemExit) as saida:
        cli.main(["amostra", "2026-11-23"])
    assert saida.value.code == 1
    erro = capsys.readouterr().err
    assert "2026-11-23" in erro and "sem conteúdo" in erro
    assert "fato_texto: 162 caracteres" in erro and "rotulo: 32 caracteres" in erro
    assert "Traceback" not in erro


def test_erro_previsto_de_ambiente_ou_video_tambem_termina_com_codigo_1(
        monkeypatch, sem_dependencias, capsys):
    monkeypatch.setattr(cli.preparo, "amostra", amostra_que_levanta(FalhaPrevista("Chrome não encontrado")))
    with pytest.raises(SystemExit) as saida:
        cli.main(["amostra", "2026-11-23"])
    assert saida.value.code == 1 and "Chrome não encontrado" in capsys.readouterr().err


def test_erro_que_nao_e_do_projeto_nao_e_achatado_e_mantem_o_traceback(monkeypatch, sem_dependencias):
    monkeypatch.setattr(cli.preparo, "amostra", amostra_que_levanta(RuntimeError("bug")))
    with pytest.raises(RuntimeError, match="bug"):
        cli.main(["amostra", "2026-11-23"])


def test_ajuda_do_servir_explica_a_regra_da_pauta_sensivel_em_linguagem_de_dona(capsys):
    with pytest.raises(SystemExit):
        cli.main(["servir", "--help"])
    ajuda = " ".join(capsys.readouterr().out.split())
    for trecho in ("silêncio publica", "Pauta sensível", "Aprovar", "13h", "acusação, processo, investigação"):
        assert trecho in ajuda


def test_ajuda_do_servir_explica_os_tres_botoes(capsys):
    with pytest.raises(SystemExit):
        cli.main(["servir", "--help"])
    ajuda = " ".join(capsys.readouterr().out.split())
    vezes = f"{config.MAX_TROCAS_DE_PAUTA} vezes por dia"
    for trecho in ("Aprovar", "Trocar pauta", "Vetar", "outra notícia", vezes, "domingo", "passarem das 13h"):
        assert trecho in ajuda


def test_pasta_temporaria_nasce_vazia_sob_os_dados_e_vira_o_tmp_do_processo(monkeypatch, tmp_path):
    antiga = tmp_path / "tmp"
    (antiga / "video_x" / "quadros").mkdir(parents=True)
    (antiga / "video_x" / "quadros" / "q00001.png").write_bytes(b"png")  # sobra de um processo que morreu
    monkeypatch.setattr(tempfile, "tempdir", None)
    monkeypatch.delenv("TMPDIR", raising=False)
    cli.usar_pasta_temporaria(tmp_path)
    assert antiga.is_dir() and list(antiga.iterdir()) == []
    assert tempfile.gettempdir() == str(antiga)
    assert cli.os.environ["TMPDIR"] == str(antiga)  # o node e o Chrome, filhos do processo, herdam


def test_servir_limpa_o_tmp_antes_de_subir(monkeypatch, sem_dependencias, tmp_path):
    limpou = []
    monkeypatch.setattr(cli, "usar_pasta_temporaria", lambda pasta: limpou.append(pasta))
    monkeypatch.setattr(cli, "servir", lambda deps: limpou.append("servindo"))
    monkeypatch.setattr(cli, "PASTA_DADOS", tmp_path)
    cli.main(["servir"])
    assert limpou == [tmp_path, "servindo"]

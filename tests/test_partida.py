"""Testa a conferência de partida: cada coisa que falta vira uma linha que diz o que é, sem valor de variável.
Consome partida.py com programas, ambiente, pastas e abertura do Chrome falsos; nada é executado de verdade.
"""
import logging
from pathlib import Path

import pytest

import cli
import config
import partida
from modelos import FalhaPrevista

VERSOES_BOAS = {"node": "v22.12.0\n", "ffmpeg": "ffmpeg version 4.4.2-0ubuntu0.22.04.1 Copyright\n",
                "ffprobe": "ffprobe version 4.4.2\n"}
SEGREDO = "valor-secreto-123"


class Maquina:
    """O que existe na máquina: programas com a saída de `--version`, o ambiente e as pastas."""

    def __init__(self, tmp_path: Path):
        self.saidas = dict(VERSOES_BOAS)
        self.ambiente = {nome: SEGREDO for nome in config.VARIAVEIS_DO_SERVIR}
        self.termos = tmp_path / "termos-proibidos.txt"
        self.termos.write_text("termo\n", encoding="utf-8")
        self.trilhas = tmp_path / "trilhas"
        self.trilhas.mkdir()
        (self.trilhas / "padrao.mp3").write_bytes(b"mp3")
        self.chrome = tmp_path / "chrome"
        self.chrome.write_text("")
        self.ambiente["CHROME_PATH"] = str(self.chrome)
        self.audio = True
        self.aberturas = 0
        self.erro_ao_abrir = None

    def executar(self, comando: list[str]) -> str | None:
        return self.saidas.get(Path(comando[0]).name)

    def abrir_chrome(self) -> None:
        self.aberturas += 1
        if self.erro_ao_abrir:
            raise self.erro_ao_abrir

    def conferir(self, variaveis=config.VARIAVEIS_DO_SERVIR) -> list[str]:
        return partida.conferir(variaveis, self.termos, self.audio, pasta_trilhas=self.trilhas,
                                ambiente=self.ambiente, executar=self.executar, abrir_chrome=self.abrir_chrome)


@pytest.fixture
def maquina(tmp_path):
    return Maquina(tmp_path)


def test_tudo_no_lugar_nao_falta_nada(maquina):
    assert maquina.conferir() == []


def test_termos_que_e_pasta_criada_pelo_docker_diz_para_apagar_e_criar_o_arquivo(maquina):
    maquina.termos.unlink()
    maquina.termos.mkdir()
    (problema,) = [p for p in maquina.conferir() if "termos" in p]
    assert "pasta" in problema and "apague" in problema and "crie o arquivo" in problema


def test_arquivo_de_termos_ausente_ou_vazio_impede_a_partida(maquina):
    maquina.termos.write_text("\n  \n", encoding="utf-8")
    assert any("termos proibidos" in p and "vazio" in p for p in maquina.conferir())
    maquina.termos.unlink()
    assert any("termos proibidos" in p and "não existe" in p for p in maquina.conferir())


def test_chrome_ausente_impede_a_partida_sem_imprimir_o_caminho(maquina):
    ausente = maquina.chrome.parent / "nao-existe"
    maquina.ambiente["CHROME_PATH"] = str(ausente)
    problemas = maquina.conferir()
    assert any("Chrome não foi encontrado" in p and "CHROME_PATH" in p for p in problemas)
    assert not any(str(ausente) in p for p in problemas) and maquina.aberturas == 0


def test_chrome_que_nao_abre_impede_a_partida_e_aponta_o_no_sandbox(maquina):
    maquina.erro_ao_abrir = FalhaPrevista(f"captura.mjs falhou (código 1): spawn {maquina.chrome} EACCES")
    problemas = maquina.conferir()
    assert maquina.aberturas == 1
    assert any("--no-sandbox" in p and "CHROME_ARGS" in p for p in problemas)
    assert not any(str(maquina.chrome) in p for p in problemas)


def test_chrome_que_abre_nao_acrescenta_problema(maquina):
    assert maquina.conferir() == [] and maquina.aberturas == 1


def test_chrome_nao_e_aberto_quando_o_node_falta(maquina):
    maquina.saidas["node"] = None
    maquina.conferir()
    assert maquina.aberturas == 0


@pytest.mark.parametrize("programa,saida,trecho", [
    ("node", None, "node não encontrado"),
    ("node", "v22.11.9\n", "node 22.11"),
    ("node", "v20.18.0\n", "node 20.18"),
    ("ffmpeg", None, "ffmpeg não encontrado"),
    ("ffmpeg", "ffmpeg version 4.3.6 Copyright\n", "ffmpeg 4.3"),
    ("ffmpeg", "ffmpeg version tem-algo-estranho\n", "não consegui ler a versão do ffmpeg"),
    ("ffprobe", None, "ffprobe não encontrado"),
])
def test_programa_ausente_ou_antigo_impede_a_partida(maquina, programa, saida, trecho):
    maquina.saidas[programa] = saida
    assert any(trecho in p for p in maquina.conferir())


@pytest.mark.parametrize("saida", ["v22.12.0\n", "v23.0.1\n", "v30.1.0\n"])
def test_node_novo_basta(maquina, saida):
    maquina.saidas["node"] = saida
    assert maquina.conferir() == []


@pytest.mark.parametrize("saida", ["ffmpeg version n7.1 Copyright\n", "ffmpeg version 9.0.2 Copyright\n",
                                   "ffmpeg version 7.0.2-static https://johnvansickle.com\n"])
def test_ffmpeg_novo_basta(maquina, saida):
    maquina.saidas["ffmpeg"] = saida
    assert maquina.conferir() == []


@pytest.mark.parametrize("saida", ["ffmpeg version N-112233-gabc1234 Copyright\n",
                                   "ffmpeg version git-2024-11-05-abc1234 Copyright\n",
                                   "ffmpeg version 2024-11-05-git-abc-full_build-www.gyan.dev Copyright\n"])
def test_ffmpeg_de_build_git_ou_nightly_basta_com_aviso_em_log(maquina, saida, caplog):
    maquina.saidas["ffmpeg"] = saida
    with caplog.at_level(logging.WARNING, logger="rotina"):
        assert maquina.conferir() == []
    assert any("ffmpeg" in r.getMessage() and "não conferida" in r.getMessage() for r in caplog.records)


def test_trilhas_sem_mp3_impede_a_partida_so_com_audio_ligado(maquina):
    (maquina.trilhas / "padrao.mp3").unlink()
    assert any("trilhas" in p for p in maquina.conferir())
    maquina.audio = False
    assert maquina.conferir() == []


def test_variavel_vazia_e_nomeada_e_o_valor_de_nenhuma_aparece(maquina):
    maquina.ambiente["BUFFER_TOKEN"] = ""
    del maquina.ambiente["R2_BUCKET"]
    problemas = maquina.conferir()
    assert any("BUFFER_TOKEN" in p for p in problemas) and any("R2_BUCKET" in p for p in problemas)
    assert not any(SEGREDO in p for p in problemas)


def test_amostra_so_exige_as_variaveis_dela(maquina):
    for nome in set(config.VARIAVEIS_DO_SERVIR) - set(config.VARIAVEIS_DA_AMOSTRA):
        del maquina.ambiente[nome]
    assert maquina.conferir(config.VARIAVEIS_DA_AMOSTRA) == []


def test_todos_os_problemas_aparecem_de_uma_vez(maquina):
    maquina.termos.unlink()
    maquina.saidas["node"] = None
    maquina.ambiente["TELEGRAM_TOKEN"] = ""
    assert len(maquina.conferir()) == 3


def test_construir_deps_so_le_variaveis_que_a_partida_confere(monkeypatch, tmp_path):
    lidas = []

    def ambiente(nome):
        lidas.append(nome)
        return "1"

    monkeypatch.setattr(config, "ambiente", ambiente)
    monkeypatch.setattr(cli, "CAMINHO_REGISTRO", tmp_path / "registro.db")
    cli.construir_deps()
    assert lidas and set(lidas) <= set(config.VARIAVEIS_DO_SERVIR)
    lidas.clear()
    cli.construir_deps(para_publicar=False)
    assert set(lidas) <= set(config.VARIAVEIS_DA_AMOSTRA)


def test_servir_nao_sobe_e_diz_o_que_falta(monkeypatch, capsys):
    monkeypatch.setattr(cli, "conferir_partida", lambda variaveis: ["variável de ambiente vazia: BUFFER_TOKEN"])
    monkeypatch.setattr(cli, "servir", lambda deps: pytest.fail("não podia subir"))
    with pytest.raises(SystemExit) as saida:
        cli.main(["servir"])
    assert saida.value.code == 1 and "BUFFER_TOKEN" in capsys.readouterr().err


def test_amostra_nao_roda_e_diz_o_que_falta(monkeypatch, capsys):
    monkeypatch.setattr(cli, "conferir_partida", lambda variaveis: ["node não encontrado no PATH"])
    monkeypatch.setattr(cli.preparo, "amostra", lambda *a: pytest.fail("não podia rodar"))
    with pytest.raises(SystemExit) as saida:
        cli.main(["amostra", "2026-11-23"])
    assert saida.value.code == 1 and "node não encontrado" in capsys.readouterr().err

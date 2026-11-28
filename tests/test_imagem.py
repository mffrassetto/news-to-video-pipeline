"""Testa os arquivos da imagem Docker sem construí-la: o que nunca pode entrar nela e o que o compose promete.
Consome Dockerfile, .dockerignore e compose.yaml como texto; nenhum Docker é executado.
"""
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PROIBIDOS_NA_IMAGEM = (".env", "amostras/", "trilhas/", "termos-proibidos.txt", "NOTAS-VERIFICACAO.md", "tests/",
                       ".venv/", "node_modules/", "dados/", "*.db")


def linhas_de(nome: str) -> list[str]:
    return [linha.strip() for linha in (RAIZ / nome).read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("caminho", PROIBIDOS_NA_IMAGEM)
def test_dockerignore_barra_o_que_nao_entra_na_imagem(caminho):
    assert caminho in linhas_de(".dockerignore")


def test_dockerfile_copia_arquivo_por_arquivo_e_roda_sem_privilegio():
    dockerfile = linhas_de("Dockerfile")
    assert "COPY . ." not in dockerfile and "COPY . ./" not in dockerfile
    assert dockerfile[-1] == "USER rotina"


def test_compose_nao_publica_porta_e_comeca_em_ensaio():
    compose = "\n".join(linhas_de("compose.yaml"))
    assert "ports:" not in compose and 'ENSAIO: "1"' in compose
    assert "container_name: mff-rotina-videos" in compose and "init: true" in compose
    # Repetidos de propósito em `environment`: um valor vazio no .env sobreporia o da imagem.
    assert "PASTA_DADOS: /dados" in compose and "CHROME_PATH: /usr/bin/chromium" in compose
    assert "name: mff-rotina-videos" in linhas_de("compose.yaml")


@pytest.mark.parametrize("montagem", ["./trilhas:/app/trilhas:ro",
                                      "./termos-proibidos.txt:/app/termos-proibidos.txt:ro"])
def test_compose_monta_material_da_dona_somente_para_leitura(montagem):
    assert f"- {montagem}" in linhas_de("compose.yaml")

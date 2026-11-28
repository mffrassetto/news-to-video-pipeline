"""Testa o registro SQLite: upsert de dia, deduplicação de URL, leitura da semana,
pausa da rotina e migração de banco antigo.
"""
import json
import sqlite3
from datetime import date, timedelta

import pytest

from registro import AVISOS_DIARIOS, CAMPOS_DO_DIA, RECUSA_TROCADA, abrir

SEGUNDA = date(2026, 11, 23)
DOMINGO = date(2026, 11, 29)


def test_gravar_dia_e_idempotente(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(date(2026, 11, 23), estado="AGUARDANDO", url="https://a/1")
    r.gravar_dia(date(2026, 11, 23), estado="PUBLICADO")
    assert r.dia(date(2026, 11, 23))["estado"] == "PUBLICADO"
    assert r.dia(date(2026, 11, 23))["url"] == "https://a/1"
    assert r.url_ja_publicada("https://a/1") is True


def test_dia_inexistente_devolve_none(tmp_path):
    assert abrir(tmp_path / "r.db").dia(SEGUNDA) is None


def test_url_so_conta_quando_publicada(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, estado="AGUARDANDO", url="https://a/1")
    assert r.url_ja_publicada("https://a/1") is False


def test_campo_desconhecido_e_recusado(tmp_path):
    r = abrir(tmp_path / "r.db")
    with pytest.raises(ValueError, match="inexistente"):
        r.gravar_dia(SEGUNDA, inexistente="x")


def test_registro_persiste_entre_aberturas(tmp_path):
    abrir(tmp_path / "r.db").gravar_dia(SEGUNDA, estado="PUBLICADO")
    assert abrir(tmp_path / "r.db").dia(SEGUNDA)["estado"] == "PUBLICADO"


def test_noticias_da_semana_traz_segunda_a_sexta(tmp_path):
    r = abrir(tmp_path / "r.db")
    for i in range(5):
        r.gravar_dia(SEGUNDA + timedelta(days=i), estado="PUBLICADO", tipo="noticia",
                     url=f"https://a/{i}", titulo=f"t{i}")
    r.gravar_dia(date(2026, 11, 28), estado="PUBLICADO", url="https://a/sab")
    r.gravar_dia(date(2026, 11, 22), estado="PUBLICADO", url="https://a/anterior")
    r.gravar_dia(DOMINGO, estado="PUBLICADO", url="https://a/dom")
    urls = [n["url"] for n in r.noticias_da_semana(DOMINGO)]
    assert urls == [f"https://a/{i}" for i in range(5)]


def test_noticias_da_semana_ignora_dia_nao_publicado(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, estado="PUBLICADO", tipo="noticia", url="https://a/0")
    r.gravar_dia(SEGUNDA + timedelta(days=1), estado="PAUSADA", tipo="noticia", url="https://a/1")
    assert [n["url"] for n in r.noticias_da_semana(DOMINGO)] == ["https://a/0"]


def test_cursor_telegram_comeca_em_zero_e_persiste(tmp_path):
    r = abrir(tmp_path / "r.db")
    assert r.cursor_telegram() == 0
    r.gravar_cursor_telegram(42)
    r.gravar_cursor_telegram(57)
    assert abrir(tmp_path / "r.db").cursor_telegram() == 57


TENTOU = "2026-11-23T08:00:00-03:00"


def test_dias_seguidos_sem_envio_conta_ate_o_ultimo_envio(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, previa_tentada_em=TENTOU, previa_enviada_em=TENTOU, sensivel=0)
    r.gravar_dia(SEGUNDA + timedelta(days=1), estado="SEM_POST", previa_tentada_em=TENTOU, sensivel=0)
    r.gravar_dia(SEGUNDA + timedelta(days=2), estado="PUBLICADO", previa_tentada_em=TENTOU, sensivel=0)
    assert r.dias_seguidos_sem_envio(SEGUNDA + timedelta(days=2)) == 2
    assert r.dias_seguidos_sem_envio(SEGUNDA) == 0


def test_dia_sem_registro_nao_conta_e_interrompe_a_sequencia(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, previa_tentada_em=TENTOU, sensivel=0)
    assert r.dias_seguidos_sem_envio(SEGUNDA + timedelta(days=1)) == 0
    assert r.dias_seguidos_sem_envio(SEGUNDA) == 1


def test_dia_sem_tentativa_de_envio_nao_conta(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, estado="SEM_POST", previa_tentada_em=TENTOU, sensivel=0)
    r.gravar_dia(SEGUNDA + timedelta(days=1), estado="SEM_POST", detalhe="preparo falhou")
    assert r.dias_seguidos_sem_envio(SEGUNDA + timedelta(days=1)) == 0


def test_dias_seguidos_sem_envio_com_registro_vazio_e_zero(tmp_path):
    assert abrir(tmp_path / "r.db").dias_seguidos_sem_envio(SEGUNDA) == 0


def test_refazimentos_volta_como_inteiro(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, refazimentos=2)
    assert r.dia(SEGUNDA)["refazimentos"] == 2


def test_gravar_dia_sem_campos_cria_linha_e_nao_sobrescreve(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA)
    assert r.dia(SEGUNDA)["estado"] is None
    r.gravar_dia(SEGUNDA, estado="PUBLICADO", url="https://a/1")
    r.gravar_dia(SEGUNDA)
    assert r.dia(SEGUNDA)["estado"] == "PUBLICADO"
    assert r.dia(SEGUNDA)["url"] == "https://a/1"


def test_noticias_da_semana_exige_domingo(tmp_path):
    with pytest.raises(ValueError, match="domingo"):
        abrir(tmp_path / "r.db").noticias_da_semana(SEGUNDA)


def test_noticias_da_semana_ignora_dia_util_que_virou_perene(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, estado="PUBLICADO", tipo="noticia", url="https://a/0")
    r.gravar_dia(SEGUNDA + timedelta(days=1), estado="PUBLICADO", tipo="perene", url="https://blog/x")
    assert [n["url"] for n in r.noticias_da_semana(DOMINGO)] == ["https://a/0"]


def test_dia_pausado_interrompe_a_contagem_de_dias_sem_envio(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, previa_tentada_em=TENTOU, sensivel=0)
    r.gravar_dia(SEGUNDA + timedelta(days=1), estado="PAUSADA")
    r.gravar_dia(SEGUNDA + timedelta(days=2), previa_tentada_em=TENTOU, sensivel=0)
    assert r.dias_seguidos_sem_envio(SEGUNDA + timedelta(days=2)) == 1


def test_pausa_da_rotina_persiste_e_pode_ser_desfeita(tmp_path):
    r = abrir(tmp_path / "r.db")
    assert r.pausada() is False
    r.gravar_pausa(True)
    assert abrir(tmp_path / "r.db").pausada() is True
    r.gravar_pausa(False)
    assert abrir(tmp_path / "r.db").pausada() is False


def test_link_que_talvez_esteja_no_ar_conta_como_usado(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, estado="SEM_POST", url="https://a/incerta", talvez_no_ar=1)
    r.gravar_dia(SEGUNDA + timedelta(days=1), estado="ENSAIADO", url="https://a/ensaio")
    r.gravar_dia(SEGUNDA + timedelta(days=2), estado="PUBLICADO", url="https://a/ok")
    assert r.links_usados() == {"https://a/incerta", "https://a/ok"}
    assert r.url_ja_publicada("https://a/incerta") and not r.url_ja_publicada("https://a/ensaio")


def test_banco_antigo_ganha_as_colunas_novas_e_preserva_os_dados(tmp_path):
    caminho = tmp_path / "antigo.db"
    antigo = sqlite3.connect(caminho)
    antigo.executescript(
        "CREATE TABLE dias (data TEXT PRIMARY KEY, estado TEXT, url TEXT);"
        "CREATE TABLE meta (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);"
        "INSERT INTO dias VALUES ('2026-11-23', 'PUBLICADO', 'https://a/1');"
    )
    antigo.commit()
    antigo.close()
    r = abrir(caminho)
    r.gravar_dia(SEGUNDA, roteiro="{}", acao_em_curso="previa")
    dia = r.dia(SEGUNDA)
    assert set(CAMPOS_DO_DIA) <= set(dia)
    assert (dia["estado"], dia["url"], dia["acao_em_curso"]) == ("PUBLICADO", "https://a/1", "previa")
    assert abrir(caminho).dia(SEGUNDA)["roteiro"] == "{}"


def test_banco_antigo_ganha_a_marca_de_ensaio_nas_recusas_e_elas_valem_na_producao(tmp_path):
    caminho = tmp_path / "antigo.db"
    antigo = sqlite3.connect(caminho)
    antigo.executescript("CREATE TABLE recusas (url TEXT NOT NULL, data TEXT NOT NULL, motivo TEXT NOT NULL, "
                         "PRIMARY KEY (url, data, motivo));"
                         "INSERT INTO recusas VALUES ('https://a/1', '2026-11-23', 'vetado');")
    antigo.commit()
    antigo.close()
    assert abrir(caminho).url_indisponivel("https://a/1", SEGUNDA)
    assert abrir(caminho).url_indisponivel("https://a/1", SEGUNDA)  # abrir de novo não migra duas vezes


def test_dias_em_aberto_traz_so_os_anteriores_sem_estado_final(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, estado="AGUARDANDO")
    r.gravar_dia(SEGUNDA + timedelta(days=1), estado="PUBLICADO")
    r.gravar_dia(SEGUNDA + timedelta(days=2))
    r.gravar_dia(SEGUNDA + timedelta(days=3), estado="APROVADO")
    finais = ("PUBLICADO", "SEM_POST")
    assert r.dias_em_aberto(SEGUNDA + timedelta(days=3), finais) == [SEGUNDA, SEGUNDA + timedelta(days=2)]


def test_ultimo_dia_antes_de_uma_data(tmp_path):
    r = abrir(tmp_path / "r.db")
    assert r.ultimo_dia_antes(DOMINGO) is None
    r.gravar_dia(SEGUNDA)
    r.gravar_dia(SEGUNDA + timedelta(days=2))
    r.gravar_dia(DOMINGO)
    assert r.ultimo_dia_antes(DOMINGO) == SEGUNDA + timedelta(days=2)


@pytest.mark.parametrize("aviso", sorted(AVISOS_DIARIOS))
def test_aviso_diario_persiste_e_vale_so_no_dia(tmp_path, aviso):
    r = abrir(tmp_path / "r.db")
    assert r.avisado_hoje(aviso, SEGUNDA) is False
    r.marcar_avisado(aviso, SEGUNDA)
    assert abrir(tmp_path / "r.db").avisado_hoje(aviso, SEGUNDA) is True
    assert r.avisado_hoje(aviso, SEGUNDA + timedelta(days=1)) is False


def test_aviso_diario_desconhecido_e_recusado(tmp_path):
    with pytest.raises(ValueError):
        abrir(tmp_path / "r.db").marcar_avisado("qualquer", SEGUNDA)


# ---------- pauta sensível

def test_banco_antigo_ganha_as_colunas_da_pauta_sensivel(tmp_path):
    caminho = tmp_path / "antigo.db"
    antigo = sqlite3.connect(caminho)
    antigo.executescript("CREATE TABLE dias (data TEXT PRIMARY KEY, estado TEXT);"
                         "INSERT INTO dias VALUES ('2026-11-23', 'AGUARDANDO');")
    antigo.commit()
    antigo.close()
    r = abrir(caminho)
    assert r.dia(SEGUNDA)["sensivel"] is None and r.dia(SEGUNDA)["lembretes_dados"] is None
    r.gravar_dia(SEGUNDA, sensivel=1, motivo_sensivel="processo", lembretes_dados=1)
    dia = abrir(caminho).dia(SEGUNDA)
    assert (dia["sensivel"], dia["motivo_sensivel"], dia["lembretes_dados"]) == (1, "processo", 1)


def test_dia_sensivel_sem_envio_nao_conta_para_a_pausa(tmp_path):
    """Spec 5.4: dia sensível sem aprovação não conta como falha (rodada 1: é pulado, não encerra a sequência)."""
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, previa_tentada_em=TENTOU, sensivel=0)
    r.gravar_dia(SEGUNDA + timedelta(days=1), estado="SEM_APROVACAO", previa_tentada_em=TENTOU, sensivel=1)
    assert r.dias_seguidos_sem_envio(SEGUNDA + timedelta(days=1)) == 1
    r.gravar_dia(SEGUNDA + timedelta(days=2), previa_tentada_em=TENTOU, sensivel=0)
    assert r.dias_seguidos_sem_envio(SEGUNDA + timedelta(days=2)) == 2


def test_dia_sensivel_sem_envio_e_pulado_na_contagem_e_a_pausa_vem(tmp_path):
    """Rodada 1: comum sem envio, sensível, comum sem envio = dois dias seguidos sem envio."""
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, previa_tentada_em=TENTOU, tipo="noticia", sensivel=0)
    r.gravar_dia(SEGUNDA + timedelta(days=1), estado="SEM_APROVACAO", previa_tentada_em=TENTOU, sensivel=1,
                 tipo="noticia")
    r.gravar_dia(SEGUNDA + timedelta(days=2), previa_tentada_em=TENTOU, tipo="noticia", sensivel=0)
    assert r.dias_seguidos_sem_envio(SEGUNDA + timedelta(days=2)) == 2


def test_banco_antigo_ganha_as_colunas_da_troca_de_pauta(tmp_path):
    caminho = tmp_path / "r.db"
    abrir(caminho).gravar_dia(SEGUNDA, estado="AGUARDANDO", url="https://a/1")
    conexao = sqlite3.connect(caminho)
    for coluna in ("trocas", "trocando", "pautas_trocadas"):
        conexao.execute(f"ALTER TABLE dias DROP COLUMN {coluna}")
    conexao.commit()
    conexao.close()
    dia = abrir(caminho).dia(SEGUNDA)
    assert dia["url"] == "https://a/1"
    assert (dia["trocas"], dia["trocando"], dia["pautas_trocadas"]) == (None, None, None)


def test_troca_recusa_a_pauta_do_dia_e_guarda_o_historico(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.gravar_dia(SEGUNDA, url="https://a/1", titulo="Primeira", veiculo="V1")
    r.registrar_troca(SEGUNDA, versao=1)
    r.gravar_dia(SEGUNDA, url="https://a/2", titulo="Segunda", veiculo="V2")
    r.registrar_troca(SEGUNDA, versao=3)
    assert json.loads(r.dia(SEGUNDA)["pautas_trocadas"]) == [
        {"url": "https://a/1", "titulo": "Primeira", "veiculo": "V1", "versao": 1},
        {"url": "https://a/2", "titulo": "Segunda", "veiculo": "V2", "versao": 3}]
    assert r.url_indisponivel("https://a/1", SEGUNDA) and r.url_indisponivel("https://a/2", SEGUNDA)


def test_artigo_perene_trocado_sai_da_fila_como_o_vetado(tmp_path):
    r = abrir(tmp_path / "r.db")
    r.recusar("https://blog/a", SEGUNDA, RECUSA_TROCADA)
    assert r.artigos_fora_da_fila() == {"https://blog/a"}

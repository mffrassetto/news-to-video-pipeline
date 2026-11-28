"""Registro SQLite do que a rotina fez em cada dia, das recusas de conteúdo e do estado da rotina (cursor, pausa).
Consome um caminho de arquivo, config (prazos das recusas) e pauta.marca_do_dia; não guarda texto da usuária.
Expõe CAMPOS_DO_DIA, AVISOS_DIARIOS, os RECUSA_*, abrir() e a classe Registro (também o histórico das pautas
trocadas). Banco antigo ganha as colunas e tabelas novas ao abrir. Aberto em ensaio, o registro grava as recusas
marcadas e as lê todas; em produção só lê as que não são de ensaio, para um veto de teste não tirar notícia nem
artigo da fila de verdade.
"""
import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import config
import pauta

# Lista fechada: nome de coluna vem do chamador, então nunca entra no SQL sem passar por aqui.
CAMPOS_DO_DIA = {
    # O que saiu, em resumo
    "estado": "TEXT", "tipo": "TEXT", "tema": "TEXT", "url": "TEXT",
    "titulo": "TEXT", "veiculo": "TEXT", "refazimentos": "INTEGER",
    "previa_enviada_em": "TEXT", "publicado_em": "TEXT", "detalhe": "TEXT",
    # A mensagem de depois de publicar saiu; sem isto, o próximo passo a manda (uma vez).
    "mensagem_publicacao_enviada_em": "TEXT",
    # Primeira tentativa de enviar a prévia; só dia com tentativa conta para a pausa automática.
    "previa_tentada_em": "TEXT",
    # Um envio terminou sem resposta legível: a prévia, com botões, pode ter chegado.
    "previa_talvez_entregue": "INTEGER",
    # Restante da Situacao da aprovação, para o dia voltar igual depois de um reinício
    "previa_enviada": "INTEGER", "ultima_tentativa_envio": "TEXT", "publicacao_pedida": "INTEGER",
    "alguma_previa_enviada": "INTEGER", "falha_de_envio_avisada": "INTEGER", "publicar_a_partir_de": "TEXT",
    "sensivel": "INTEGER", "lembretes_dados": "INTEGER", "versao_entregue_em": "TEXT",
    "trocas": "INTEGER", "trocando": "INTEGER",
    # Pautas descartadas pelo botão "Trocar pauta", em ordem: lista JSON de {url, titulo, veiculo}.
    "pautas_trocadas": "TEXT",
    # Por que a pauta é sensível (modelo, rede de palavras ou item do resumo): vai na prévia.
    "motivo_sensivel": "TEXT",
    # Conteúdo do dia
    "publicada_em": "TEXT", "texto_fonte": "TEXT", "roteiro": "TEXT", "versao": "INTEGER",
    "video": "TEXT", "capa": "TEXT", "artigo_url": "TEXT", "video_enviado": "INTEGER",
    # Idempotência: ação com efeito externo anunciada antes e limpa depois do resultado
    "acao_em_curso": "TEXT", "publicacao_tentada_em": "TEXT",
    # Resultado da publicação (dicionários rede -> id ou motivo, em JSON)
    "video_url": "TEXT", "redes_feitas": "TEXT", "redes_recusadas": "TEXT",
    "redes_incertas": "TEXT", "talvez_no_ar": "INTEGER", "conferido_em": "TEXT",
    # Custo e tempo
    "duracao_video_s": "REAL", "tokens": "INTEGER",
    # Áudio: modo usado (fala+trilha, trilha, nenhum, desligado), por que caiu de degrau, caracteres
    # cobrados da ElevenLabs no dia e duração do vídeo que vale.
    "audio_modo": "TEXT", "audio_motivo": "TEXT", "audio_caracteres": "INTEGER", "video_final_s": "REAL",
    # A soma das cenas da versão que vale: a conferência de antes de publicar exige a mesma duração do preparo.
    "video_planejado_s": "REAL",
    # Preparo que falhou por erro inesperado: quantas vezes e quando tenta de novo (rotina._preparar_e_tratar).
    "falhas_de_preparo": "INTEGER", "preparo_retentar_em": "TEXT",
    # Dia de notícia que virou perene de reserva: por que a notícia ficou de fora (vai na prévia).
    "motivo_reserva": "TEXT",
}

_ESQUEMA = f"""
CREATE TABLE IF NOT EXISTS dias (
    data TEXT PRIMARY KEY,
    {", ".join(f"{campo} {tipo}" for campo, tipo in CAMPOS_DO_DIA.items())}
);
CREATE TABLE IF NOT EXISTS recusas (
    url TEXT NOT NULL,
    data TEXT NOT NULL,
    motivo TEXT NOT NULL,
    ensaio INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (url, data, motivo)
);
CREATE TABLE IF NOT EXISTS meta (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
"""

_CHAVE_CURSOR = "cursor_telegram"
_CHAVE_PAUSA = "rotina_pausada"
_CHAVE_PAUSA_DESDE = "rotina_pausada_desde"
# Avisos que saem no máximo uma vez por dia; a chave na tabela meta é "<aviso>_avisado_em".
AVISOS_DIARIOS = frozenset({"erro_no_laco", "lacunas", "pausada"})
_DIAS_UTEIS_DA_SEMANA = 5
_DOMINGO = 6  # date.weekday()
_ESTADO_PUBLICADO = "PUBLICADO"
_ESTADO_ENSAIADO = "ENSAIADO"
# Por que um conteúdo foi recusado (tabela recusas): a coleta e a fila do blog o deixam de fora (config).
RECUSA_VETADO, RECUSA_SEM_APROVACAO, RECUSA_REPROVADO = "vetado", "sem_aprovacao", "reprovado"
RECUSA_TROCADA = "trocada"
# Artigo perene com uma destas recusas nunca volta à fila: a dona o descartou.
_RECUSAS_DEFINITIVAS_DO_ARTIGO = (RECUSA_VETADO, RECUSA_TROCADA)
_MARCAS_DEFINITIVAS = ", ".join("?" * len(_RECUSAS_DEFINITIVAS_DO_ARTIGO))
# A recusa vale se não é de ensaio, ou se quem lê é o ensaio (o parâmetro é int(self._ensaio)).
_RECUSA_VALE = "(ensaio = 0 OR ?)"
# Um link conta como usado se saiu ou se uma publicação real pode tê-lo posto no ar sem confirmação.
_CONDICAO_USADO = "(estado = 'PUBLICADO' OR talvez_no_ar = 1)"


def abrir(caminho: Path, ensaio: bool = False) -> "Registro":
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conexao = sqlite3.connect(caminho)
    conexao.row_factory = sqlite3.Row
    conexao.executescript(_ESQUEMA)
    _migrar(conexao)
    return Registro(conexao, ensaio)


def _colunas(conexao: sqlite3.Connection, tabela: str) -> set[str]:
    return {linha["name"] for linha in conexao.execute(f"PRAGMA table_info({tabela})")}


def _migrar(conexao: sqlite3.Connection) -> None:
    """Só para a frente: acrescenta as colunas que o banco ainda não tem, sem tocar nos dados. As recusas de antes
    da marca de ensaio ficam como de produção (o padrão da coluna)."""
    existentes = _colunas(conexao, "dias")
    with conexao:
        for campo, tipo in CAMPOS_DO_DIA.items():
            if campo not in existentes:
                conexao.execute(f"ALTER TABLE dias ADD COLUMN {campo} {tipo}")
        if "ensaio" not in _colunas(conexao, "recusas"):
            conexao.execute("ALTER TABLE recusas ADD COLUMN ensaio INTEGER NOT NULL DEFAULT 0")


def _url_da_versao(dia: dict, versao: int | None) -> str | None:
    """A pauta que a prévia `versao` mostrou: a primeira trocada que ia até essa versão, ou a atual. Entrada antiga
    do histórico, sem versão, não casa."""
    if versao is not None:
        for trocada in json.loads(dia["pautas_trocadas"] or "[]"):
            if versao <= trocada.get("versao", 0):
                return trocada["url"]
    return dia["url"]


def _chave_de_aviso(aviso: str) -> str:
    if aviso not in AVISOS_DIARIOS:
        raise ValueError(f"Aviso diário desconhecido: {aviso}")
    return f"{aviso}_avisado_em"


class Registro:
    def __init__(self, conexao: sqlite3.Connection, ensaio: bool = False):
        self._conexao = conexao
        self._ensaio = ensaio

    def dia(self, data: date) -> dict | None:
        linha = self._conexao.execute(
            "SELECT * FROM dias WHERE data = ?", (data.isoformat(),)
        ).fetchone()
        return dict(linha) if linha else None

    def gravar_dia(self, data: date, **campos) -> None:
        desconhecidos = set(campos) - set(CAMPOS_DO_DIA)
        if desconhecidos:
            raise ValueError(f"Campo inexistente no registro: {sorted(desconhecidos)}")
        nomes = ["data", *campos]
        atualizacao = ", ".join(f"{n} = excluded.{n}" for n in campos) or "data = data"
        with self._conexao:
            self._conexao.execute(
                f"INSERT INTO dias ({', '.join(nomes)}) "
                f"VALUES ({', '.join('?' * len(nomes))}) "
                f"ON CONFLICT(data) DO UPDATE SET {atualizacao}",
                (data.isoformat(), *campos.values()),
            )

    def links_usados(self) -> set[str]:
        linhas = self._conexao.execute(
            f"SELECT url FROM dias WHERE url IS NOT NULL AND {_CONDICAO_USADO}"
        ).fetchall()
        return {linha["url"] for linha in linhas}

    def url_ja_publicada(self, url: str) -> bool:
        linha = self._conexao.execute(
            f"SELECT 1 FROM dias WHERE url = ? AND {_CONDICAO_USADO}", (url,)
        ).fetchone()
        return linha is not None

    def recusar(self, url: str, data: date, motivo: str) -> None:
        with self._conexao:
            # Mesma recusa de ensaio e de produção: a produção prevalece (MIN), senão ela sumiria em silêncio.
            self._conexao.execute(
                "INSERT INTO recusas (url, data, motivo, ensaio) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(url, data, motivo) DO UPDATE SET ensaio = MIN(ensaio, excluded.ensaio)",
                (url, data.isoformat(), motivo, int(self._ensaio)))

    def recusar_dia(self, data: date, motivo: str, versao: int | None = None) -> None:
        """Recusa o conteúdo do dia, se houver: o da `versao` dada (depois de uma troca, a prévia antiga é de outra
        pauta) ou, sem versão, o que está gravado no dia."""
        dia = self.dia(data)
        url = dia and _url_da_versao(dia, versao)
        if url:
            self.recusar(url, data, motivo)

    def registrar_troca(self, data: date, versao: int) -> None:
        """A pauta do dia foi trocada: vira recusa, como as outras, e entra no histórico do dia com a última versão
        de prévia que a mostrou."""
        dia = self.dia(data)
        if not dia or not dia["url"]:
            return
        self.recusar(dia["url"], data, RECUSA_TROCADA)
        historico = json.loads(dia["pautas_trocadas"] or "[]")
        historico.append({"url": dia["url"], "titulo": dia["titulo"], "veiculo": dia["veiculo"], "versao": versao})
        self.gravar_dia(data, pautas_trocadas=json.dumps(historico, ensure_ascii=False))

    def url_indisponivel(self, url: str, hoje: date) -> bool:
        """Publicada (ou talvez no ar), ou recusada há no máximo config.DIAS_DE_RECUSA_DA_NOTICIA dias."""
        desde = hoje - timedelta(days=config.DIAS_DE_RECUSA_DA_NOTICIA)
        recusada = self._conexao.execute(
            f"SELECT 1 FROM recusas WHERE url = ? AND data BETWEEN ? AND ? AND {_RECUSA_VALE}",
            (url, desde.isoformat(), hoje.isoformat(), int(self._ensaio))).fetchone()
        return recusada is not None or self.url_ja_publicada(url)

    def artigos_fora_da_fila(self) -> set[str]:
        """Artigos perenes que não voltam: vetados ou trocados, ou reprovados em config.TENTATIVAS_DO_ARTIGO_REPROVADO
        dias diferentes (um artigo que sempre reprova não prende a fila)."""
        linhas = self._conexao.execute(
            f"SELECT url FROM recusas WHERE {_RECUSA_VALE} GROUP BY url "
            f"HAVING SUM(motivo IN ({_MARCAS_DEFINITIVAS})) > 0 "
            "OR COUNT(DISTINCT CASE WHEN motivo = ? THEN data END) >= ?",
            (int(self._ensaio), *_RECUSAS_DEFINITIVAS_DO_ARTIGO, RECUSA_REPROVADO,
             config.TENTATIVAS_DO_ARTIGO_REPROVADO)).fetchall()
        return {linha["url"] for linha in linhas}

    def noticias_da_semana(self, domingo: date, com_ensaiados: bool = False) -> list[dict]:
        """As notícias publicadas de segunda a sexta. `com_ensaiados` só no ensaio: lá nada vai ao ar, e o domingo
        precisa dos dias ensaiados para ser exercitado; fora dele um dia ensaiado nunca entra no resumo."""
        if domingo.weekday() != _DOMINGO:
            raise ValueError(f"Esperava um domingo, recebi {domingo.isoformat()}")
        segunda = domingo - timedelta(days=6)
        sexta = segunda + timedelta(days=_DIAS_UTEIS_DA_SEMANA - 1)
        estados = (_ESTADO_PUBLICADO, _ESTADO_ENSAIADO) if com_ensaiados else (_ESTADO_PUBLICADO,)
        # Dia útil que virou conteúdo perene publicou um artigo do blog, não uma notícia.
        linhas = self._conexao.execute(
            f"SELECT * FROM dias WHERE data BETWEEN ? AND ? AND estado IN ({', '.join('?' * len(estados))}) "
            "AND tipo = 'noticia' AND url IS NOT NULL ORDER BY data",
            (segunda.isoformat(), sexta.isoformat(), *estados),
        ).fetchall()
        return [dict(linha) for linha in linhas]

    def dias_em_aberto(self, antes_de: date, estados_finais: tuple[str, ...]) -> list[date]:
        """Dias anteriores a `antes_de` cujo estado não é final: ficaram parados no meio."""
        marcas = ", ".join("?" * len(estados_finais))
        linhas = self._conexao.execute(
            f"SELECT data FROM dias WHERE data < ? AND (estado IS NULL OR estado NOT IN ({marcas})) ORDER BY data",
            (antes_de.isoformat(), *estados_finais),
        ).fetchall()
        return [date.fromisoformat(linha["data"]) for linha in linhas]

    def cursor_telegram(self) -> int:
        return int(self._ler_meta(_CHAVE_CURSOR) or 0)

    def gravar_cursor_telegram(self, valor: int) -> None:
        self._gravar_meta(_CHAVE_CURSOR, str(valor))

    def pausada(self) -> bool:
        return self._ler_meta(_CHAVE_PAUSA) == "1"

    def gravar_pausa(self, pausada: bool, desde: date | None = None) -> None:
        self._gravar_meta(_CHAVE_PAUSA, "1" if pausada else "0")
        self._gravar_meta(_CHAVE_PAUSA_DESDE, desde.isoformat() if pausada and desde else "")

    def pausada_desde(self) -> date | None:
        valor = self._ler_meta(_CHAVE_PAUSA_DESDE) if self.pausada() else None
        return date.fromisoformat(valor) if valor else None

    def dias_seguidos_sem_envio(self, ate: date) -> int:
        """Conta dias consecutivos, de `ate` para trás, em que a prévia foi tentada e nenhuma saiu.
        Dia sem tentativa (preparo falhou, início tarde, pausa, sem registro) não é falha do
        Telegram: não conta e encerra a sequência. Dia de pauta sensível sem envio é pulado: não conta, mas a falha
        do Telegram dos dias em volta continua seguida (spec 5.4)."""
        contagem, dia = 0, ate
        while (registro := self.dia(dia)) and registro["previa_tentada_em"] and not registro["previa_enviada_em"]:
            contagem += not pauta.marca_do_dia(registro).sensivel
            dia -= timedelta(days=1)
        return contagem

    def ultimo_dia_antes(self, data: date) -> date | None:
        linha = self._conexao.execute(
            "SELECT MAX(data) AS d FROM dias WHERE data < ?", (data.isoformat(),)
        ).fetchone()
        return date.fromisoformat(linha["d"]) if linha["d"] else None

    def avisado_hoje(self, aviso: str, data: date) -> bool:
        return self._ler_meta(_chave_de_aviso(aviso)) == data.isoformat()

    def marcar_avisado(self, aviso: str, data: date) -> None:
        self._gravar_meta(_chave_de_aviso(aviso), data.isoformat())

    def _ler_meta(self, chave: str) -> str | None:
        linha = self._conexao.execute("SELECT valor FROM meta WHERE chave = ?", (chave,)).fetchone()
        return linha["valor"] if linha else None

    def _gravar_meta(self, chave: str, valor: str) -> None:
        with self._conexao:
            self._conexao.execute(
                "INSERT INTO meta (chave, valor) VALUES (?, ?) "
                "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                (chave, valor),
            )

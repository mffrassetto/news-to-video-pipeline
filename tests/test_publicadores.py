"""Testa publicadores.py com HTTP e cliente S3 falsos: Buffer, hospedagem R2 e artigo no WordPress.
Consome publicadores.py e config.py; nenhuma chamada de rede real.
"""
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from config import CANAIS_BUFFER, FUSO, TIMEOUT_PUBLICACAO_S, USER_AGENT_NAVEGADOR
from publicadores import ArtigoFalhou, Buffer, Hospedagem, HospedagemFalhou, PublicacaoParcial, WordPress

TOKEN = "BUF-SEGREDO-123"
LEGENDAS = {"tiktok": "legenda tt", "instagram": "legenda ig", "facebook": "legenda fb"}
URL_VIDEO = "https://midia.exemplo.com/2026-11-21-ab12cd34.mp4"
CANAIS = {"tiktok": "c-tt", "instagram": "c-ig", "facebook": "c-fb"}
REDE_DO_CANAL = {canal: rede for rede, canal in CANAIS.items()}
AGORA = datetime(2026, 11, 21, 12, 0, tzinfo=FUSO)


class Resposta:
    def __init__(self, status=200, corpo=None, cabecalhos=None, texto="", json_invalido=False, url=""):
        self.status_code = status
        self.url = url
        self._corpo = corpo
        self.headers = cabecalhos or {}
        self.text = texto
        self._json_invalido = json_invalido

    def json(self):
        if self._json_invalido:
            raise ValueError("não é JSON")
        return self._corpo


def sucesso(id_, status="sending", erro=None):
    post = {"id": id_, "status": status, "error": erro}
    return Resposta(corpo={"data": {"createPost": {"__typename": "PostActionSuccess", "post": post}}})


def erro(tipo, mensagem):
    return Resposta(corpo={"data": {"createPost": {"__typename": tipo, "message": mensagem}}})


def apagado(ok=True):
    tipo = "DeletePostSuccess" if ok else "VoidMutationError"
    return Resposta(corpo={"data": {"deletePost": {"__typename": tipo}}})


class BufferHttpFalso:
    """Responde por canal (valor Exception é levantado); guarda cada requisição."""

    def __init__(self, respostas=None, resposta_apagar=None, resposta_estado=None):
        self.chamadas = []
        self._respostas = respostas or {}
        self._resposta_apagar = resposta_apagar or apagado()
        self._resposta_estado = resposta_estado

    def _chamadas_de(self, operacao):
        return [a for _, a in self.chamadas if operacao in a["json"]["query"]]

    @property
    def criacoes(self):
        return [a["json"]["variables"]["input"] for a in self._chamadas_de("createPost")]

    @property
    def apagamentos(self):
        return [a["json"]["variables"]["input"]["id"] for a in self._chamadas_de("deletePost")]

    @property
    def redes_chamadas(self):
        return [REDE_DO_CANAL[c["channelId"]] for c in self.criacoes]

    def post(self, url, **argumentos):
        self.chamadas.append((url, argumentos))
        consulta = argumentos["json"]["query"]
        if "deletePost" in consulta:
            return self._resposta_apagar
        if "createPost" not in consulta:
            return self._resposta_estado
        rede = REDE_DO_CANAL[argumentos["json"]["variables"]["input"]["channelId"]]
        resposta = self._respostas.get(rede, sucesso("id-" + rede))
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


def entrada(http, rede):
    return next(c for c in http.criacoes if c["channelId"] == CANAIS[rede])


def novo_buffer(http, canais=CANAIS):
    return Buffer(TOKEN, canais, http=http)


def publicar_e_capturar(http, ja=None, **kw):
    with pytest.raises(PublicacaoParcial) as e:
        novo_buffer(http).publicar(URL_VIDEO, LEGENDAS, ja or {}, **kw)
    return e.value


def test_publica_nas_tres_redes_com_a_legenda_de_cada_uma():
    http = BufferHttpFalso()
    resultado = novo_buffer(http).publicar(URL_VIDEO, LEGENDAS, {})
    assert resultado == {"tiktok": "id-tiktok", "instagram": "id-instagram", "facebook": "id-facebook"}
    for rede, legenda in LEGENDAS.items():
        dados = entrada(http, rede)
        assert dados["text"] == legenda
        assert dados["assets"] == [{"video": {"url": URL_VIDEO}}]
        assert (dados["mode"], dados["schedulingType"]) == ("shareNow", "automatic")
        assert dados["needsApproval"] is False and dados["tagIds"] == []
        assert "saveToDraft" not in dados and "dueAt" not in dados
    assert entrada(http, "instagram")["metadata"] == {"instagram": {"type": "reel", "shouldShareToFeed": True}}
    assert entrada(http, "facebook")["metadata"] == {"facebook": {"type": "reel"}}
    assert "metadata" not in entrada(http, "tiktok")
    url, args = http.chamadas[0]
    assert url == "https://api.buffer.com"
    assert args["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert args["timeout"] == TIMEOUT_PUBLICACAO_S
    consulta = args["json"]["query"]
    assert "__typename" in consulta and "status" in consulta and "error" in consulta


def test_falha_em_uma_rede_levanta_parcial_com_o_que_saiu():
    http = BufferHttpFalso({"facebook": erro("InvalidInputError", "video recusado")})
    e = publicar_e_capturar(http)
    assert set(e.feitas) == {"tiktok", "instagram"} and set(e.falhas) == {"facebook"} and e.incertas == {}
    assert "video recusado" in e.falhas["facebook"]


def test_rede_que_falha_nao_impede_as_seguintes():
    http = BufferHttpFalso({"tiktok": erro("UnexpectedError", "x")})
    publicar_e_capturar(http)
    assert http.redes_chamadas == ["tiktok", "instagram", "facebook"]


def test_nova_tentativa_nao_republica_o_que_ja_saiu():
    http = BufferHttpFalso()
    resultado = novo_buffer(http).publicar(URL_VIDEO, LEGENDAS, {"tiktok": "1", "instagram": "2"})
    assert http.redes_chamadas == ["facebook"]
    assert resultado == {"tiktok": "1", "instagram": "2", "facebook": "id-facebook"}


def test_parcial_inclui_o_que_ja_estava_publicado():
    http = BufferHttpFalso({"facebook": erro("LimitReachedError", "limite")})
    e = publicar_e_capturar(http, {"tiktok": "1"})
    assert e.feitas == {"tiktok": "1", "instagram": "id-instagram"}


def test_nenhuma_rede_publicada_ainda_levanta_parcial_vazio():
    http = BufferHttpFalso({r: erro("UnexpectedError", "fora") for r in LEGENDAS})
    e = publicar_e_capturar(http)
    assert e.feitas == {} and set(e.falhas) == set(LEGENDAS)


def test_http_4xx_e_recusada_so_daquela_rede():
    e = publicar_e_capturar(BufferHttpFalso({"instagram": Resposta(status=401, corpo={})}))
    assert set(e.falhas) == {"instagram"} and "401" in e.falhas["instagram"] and e.incertas == {}


# Resultado ambíguo nunca vira "não publicado": cada caso cai em incertas e preserva as outras redes.
CASOS_INCERTOS = {
    "timeout": TimeoutError(f"estourou {TOKEN}"),
    "conexao": ConnectionError("caiu"),
    "excecao_qualquer": RuntimeError("inesperada"),
    "http_504": Resposta(status=504, corpo={}),
    "http_500": Resposta(status=500, corpo={}),
    "200_html": Resposta(corpo=None, json_invalido=True),
    "200_lista": Resposta(corpo=[1, 2]),
    "200_sem_data": Resposta(corpo={"errors": [{"message": "x"}]}),
    "200_formato_estranho": Resposta(corpo={"data": {"createPost": {"__typename": "PostActionSuccess"}}}),
    "id_vazio": sucesso(""),
    "id_nulo": sucesso(None),
}


@pytest.mark.parametrize("caso", CASOS_INCERTOS)
def test_desfecho_ambiguo_e_incerto_e_preserva_as_redes_feitas(caso):
    e = publicar_e_capturar(BufferHttpFalso({"instagram": CASOS_INCERTOS[caso]}))
    assert set(e.incertas) == {"instagram"} and e.falhas == {}
    assert set(e.feitas) == {"tiktok", "facebook"}
    assert TOKEN not in str(e) and TOKEN not in repr(e.incertas)


def test_canal_ausente_e_recusada_e_as_outras_seguem():
    http = BufferHttpFalso()
    with pytest.raises(PublicacaoParcial) as parcial:
        novo_buffer(http, {"tiktok": "c-tt", "facebook": "c-fb"}).publicar(URL_VIDEO, LEGENDAS, {})
    assert set(parcial.value.falhas) == {"instagram"} and set(parcial.value.feitas) == {"tiktok", "facebook"}


def test_post_com_erro_na_resposta_e_recusada():
    http = BufferHttpFalso({"tiktok": sucesso("x", status="error", erro={"message": "formato"})})
    e = publicar_e_capturar(http)
    assert set(e.falhas) == {"tiktok"} and "formato" in e.falhas["tiktok"]


def test_parcial_tem_mensagem_legivel_e_atributos():
    e = publicar_e_capturar(BufferHttpFalso({"tiktok": erro("UnexpectedError", "x")}))
    assert str(e).startswith("Publicação incompleta") and isinstance(e.incertas, dict)


def test_estado_devolve_status_e_erro_do_post():
    corpo = {"data": {"post": {"status": "error", "error": {"message": "vídeo inválido"}}}}
    http = BufferHttpFalso(resposta_estado=Resposta(corpo=corpo))
    assert novo_buffer(http).estado("p1") == ("error", "vídeo inválido")
    assert http.chamadas[0][1]["json"]["variables"] == {"input": {"id": "p1"}}


def test_estado_sem_erro_devolve_none():
    corpo = {"data": {"post": {"status": "sent", "error": None}}}
    assert novo_buffer(BufferHttpFalso(resposta_estado=Resposta(corpo=corpo))).estado("p1") == ("sent", None)


def test_apagar_confirma_so_com_delete_post_success():
    assert novo_buffer(BufferHttpFalso()).apagar("p1") is True
    assert novo_buffer(BufferHttpFalso(resposta_apagar=apagado(False))).apagar("p1") is False
    assert novo_buffer(BufferHttpFalso(resposta_apagar=Resposta(status=500))).apagar("p1") is False


def test_ensaio_nunca_publica_agenda_um_ano_adiante_e_apaga_o_que_criou():
    http = BufferHttpFalso()
    resultado = novo_buffer(http).publicar(URL_VIDEO, LEGENDAS, {}, ensaio=True, agora=AGORA)
    assert resultado == {"tiktok": "id-tiktok", "instagram": "id-instagram", "facebook": "id-facebook"}
    for dados in http.criacoes:
        assert dados["mode"] == "customScheduled" and dados["saveToDraft"] is True
        assert dados["dueAt"] == (AGORA + timedelta(days=365)).isoformat()
    assert all(c["mode"] != "shareNow" for c in http.criacoes)
    assert sorted(http.apagamentos) == sorted(resultado.values())


def test_ensaio_que_nao_consegue_apagar_e_incerto_e_diz_qual_post():
    http = BufferHttpFalso(resposta_apagar=apagado(False))
    e = publicar_e_capturar(http, ensaio=True, agora=AGORA)
    assert set(e.incertas) == set(LEGENDAS) and "id-tiktok" in e.incertas["tiktok"]


def test_ensaio_com_post_criado_em_erro_apaga_antes_de_classificar_como_recusado():
    http = BufferHttpFalso({"tiktok": sucesso("id-erro", status="error", erro={"message": "formato"})})
    e = publicar_e_capturar(http, ensaio=True, agora=AGORA)
    assert "id-erro" in http.apagamentos
    assert set(e.falhas) == {"tiktok"} and "formato" in e.falhas["tiktok"]


def test_ensaio_com_post_em_erro_que_nao_apaga_vira_incerto_com_o_id():
    http = BufferHttpFalso({"tiktok": sucesso("id-erro", status="error", erro={"message": "formato"})},
                           resposta_apagar=apagado(False))
    e = publicar_e_capturar(http, ensaio=True, agora=AGORA)
    assert "tiktok" in e.incertas and "id-erro" in e.incertas["tiktok"]


def test_reprs_do_buffer_nao_mostram_o_token():
    texto = repr(novo_buffer(BufferHttpFalso()))
    assert texto.startswith("Buffer(") and "tiktok" in texto and TOKEN not in texto


def test_canais_reais_cobrem_as_tres_redes():
    assert set(CANAIS_BUFFER) == {"tiktok", "instagram", "facebook"}


# ---------- Hospedagem ----------

class S3Falso:
    def __init__(self, falha_ao_apagar=False):
        self.enviados = []
        self.removidos = []
        self._falha_ao_apagar = falha_ao_apagar

    def upload_file(self, caminho, bucket, chave, ExtraArgs=None):
        self.enviados.append((caminho, bucket, chave, ExtraArgs))

    def delete_object(self, Bucket, Key):
        if self._falha_ao_apagar:
            raise RuntimeError("sem permissão")
        self.removidos.append((Bucket, Key))


class HttpHead:
    def __init__(self, resposta=None, excecao=None):
        self._resposta = resposta
        self._excecao = excecao
        self.heads = []

    def head(self, url, **argumentos):
        self.heads.append(url)
        if self._excecao:
            raise self._excecao
        return self._resposta


def video_ok():
    return Resposta(200, cabecalhos={"Content-Type": "video/mp4"})


def nova_hospedagem(s3, http):
    return Hospedagem("conta", "CHAVE-X", "SEGREDO-Y", "bucket", "https://midia.exemplo.com/", cliente=s3, http=http)


@pytest.fixture
def video(tmp_path):
    arquivo = tmp_path / "v.mp4"
    arquivo.write_bytes(b"x")
    return arquivo


def test_hospedagem_devolve_url_publica_e_confere_que_responde(video):
    s3, http = S3Falso(), HttpHead(video_ok())
    url = nova_hospedagem(s3, http).enviar(video, "2026-11-21")
    caminho, bucket, chave, extra = s3.enviados[0]
    assert (caminho, bucket, extra) == (str(video), "bucket", {"ContentType": "video/mp4"})
    assert chave.startswith("2026-11-21-") and chave.endswith(".mp4") and len(chave) == len("2026-11-21-") + 8 + 4
    assert url == f"https://midia.exemplo.com/{chave}" and http.heads == [url]


def test_nomes_de_objeto_nao_se_repetem(video):
    h = nova_hospedagem(S3Falso(), HttpHead(video_ok()))
    assert h.enviar(video, "2026-11-21") != h.enviar(video, "2026-11-21")


@pytest.mark.parametrize("resposta", [
    Resposta(404, cabecalhos={"Content-Type": "video/mp4"}),
    Resposta(200, cabecalhos={"Content-Type": "text/html"}),
    Resposta(200, cabecalhos={}),
])
def test_hospedagem_que_nao_responde_levanta_erro_e_apaga_o_objeto(video, resposta):
    s3 = S3Falso()
    with pytest.raises(HospedagemFalhou):
        nova_hospedagem(s3, HttpHead(resposta)).enviar(video, "2026-11-21")
    assert s3.removidos == [("bucket", s3.enviados[0][2])]


def test_erro_de_transporte_no_head_vira_hospedagem_falhou(video):
    s3 = S3Falso()
    with pytest.raises(HospedagemFalhou, match="transporte"):
        nova_hospedagem(s3, HttpHead(excecao=TimeoutError("lento"))).enviar(video, "2026-11-21")
    assert len(s3.removidos) == 1


def test_falha_ao_apagar_o_objeto_nao_esconde_o_erro_da_conferencia(video):
    s3 = S3Falso(falha_ao_apagar=True)
    with pytest.raises(HospedagemFalhou, match="HTTP 404"):
        nova_hospedagem(s3, HttpHead(Resposta(404))).enviar(video, "2026-11-21")


def test_erro_no_envio_ao_r2_vira_hospedagem_falhou_sem_credencial(video):
    class S3QueFalha(S3Falso):
        def upload_file(self, *argumentos, **nomeados):
            raise RuntimeError("acesso negado para CHAVE-X SEGREDO-Y")

    with pytest.raises(HospedagemFalhou) as e:
        nova_hospedagem(S3QueFalha(), HttpHead(video_ok())).enviar(video, "2026-11-21")
    assert "CHAVE-X" not in str(e.value) and "SEGREDO-Y" not in str(e.value)
    assert "RuntimeError" in str(e.value)


def test_hospedagem_falhou_tem_mensagem_legivel():
    assert str(HospedagemFalhou("x")).startswith("Hospedagem do vídeo falhou")


def test_repr_da_hospedagem_mostra_o_bucket_e_nenhum_segredo():
    texto = repr(nova_hospedagem(S3Falso(), HttpHead(video_ok())))
    assert texto.startswith("Hospedagem(") and "bucket" in texto
    assert "CHAVE-X" not in texto and "SEGREDO-Y" not in texto


def test_hospedagem_nao_apaga_video_do_bucket_por_conta_propria():
    # Expurgo do R2 é decisão da dona, ainda não tomada: o método de 30 dias saiu (README, "Vídeos no R2").
    assert not hasattr(Hospedagem, "apagar_antigos")


# ---------- WordPress ----------

SENHA = "abcd efgh ijkl mnop"
LINK = "https://site.com/post-x/"
SLUG = "post-x"


class WpHttpFalso:
    def __init__(self, existentes=None, status_post=201, resposta_post=None, status_get=200, corpo_get="", excecao=None,
                 url_final=None):
        self.chamadas = 0
        self._url_final = url_final
        self.posts = []
        self.gets = []
        self._existentes = existentes or []
        self._status_post = status_post
        self._resposta_post = {"link": LINK} if resposta_post is None else resposta_post
        self._status_get = status_get
        self._corpo_get = corpo_get
        self._excecao = excecao

    def post(self, url, **argumentos):
        self.chamadas += 1
        if self._excecao:
            raise self._excecao
        self.posts.append((url, argumentos))
        if url.endswith("/media"):
            return Resposta(201, {"id": 77})
        return Resposta(self._status_post, self._resposta_post)

    def get(self, url, **argumentos):
        self.chamadas += 1
        if self._excecao:
            raise self._excecao
        self.gets.append((url, argumentos))
        if url.endswith("/posts"):
            return Resposta(200, self._existentes)
        return Resposta(self._status_get, texto=self._corpo_get, url=self._url_final or url)


@pytest.fixture
def capa(tmp_path):
    arquivo = tmp_path / "capa.png"
    arquivo.write_bytes(b"\x89PNG")
    return arquivo


def novo_wp(http):
    return WordPress("https://site.com", "autora", SENHA, 12, http=http)


def publicar_wp(http, capa, titulo="T", descricao="D", corpo="texto", **kw):
    return novo_wp(http).publicar(titulo, descricao, corpo, capa, SLUG, **kw)


def test_artigo_com_e_comercial_e_recusado_antes_de_qualquer_requisicao(capa):
    http = WpHttpFalso()
    with pytest.raises(ValueError, match="&"):
        publicar_wp(http, capa, corpo="Pesquisa & desenvolvimento")
    assert http.chamadas == 0


@pytest.mark.parametrize("titulo,descricao", [("A & B", "D"), ("T", "D & E")])
def test_e_comercial_no_titulo_ou_na_descricao_tambem_e_recusado(capa, titulo, descricao):
    http = WpHttpFalso()
    with pytest.raises(ValueError, match="&"):
        publicar_wp(http, capa, titulo, descricao)
    assert http.chamadas == 0


def test_e_comercial_que_nasceria_da_conversao_tambem_e_recusado(capa):
    http = WpHttpFalso()
    with pytest.raises(ValueError, match="&"):
        publicar_wp(http, capa, corpo="cinco > quatro")
    assert http.chamadas == 0


def test_html_cru_no_markdown_e_recusado(capa):
    http = WpHttpFalso()
    with pytest.raises(ValueError, match="<"):
        publicar_wp(http, capa, corpo="texto <script>alert(1)</script>")
    assert http.chamadas == 0


@pytest.mark.parametrize("nome", ["capa & cia.png", "capa-ação.png"])
def test_nome_da_capa_com_e_comercial_ou_nao_ascii_e_recusado(tmp_path, nome):
    arquivo = tmp_path / nome
    arquivo.write_bytes(b"x")
    http = WpHttpFalso()
    with pytest.raises(ValueError):
        publicar_wp(http, arquivo)
    assert http.chamadas == 0


def test_markdown_vira_html_e_a_capa_vira_imagem_destacada(capa):
    http = WpHttpFalso()
    link = publicar_wp(http, capa, "Título", "Resumo", "## Subtítulo\n\nTexto **forte**.")
    assert link == LINK
    (url_midia, midia), (url_post, post) = http.posts
    assert url_midia == "https://site.com/wp-json/wp/v2/media" and midia["data"] == b"\x89PNG"
    assert midia["headers"]["Content-Type"] == "image/png"
    assert "capa.png" in midia["headers"]["Content-Disposition"]
    assert url_post == "https://site.com/wp-json/wp/v2/posts"
    corpo = post["json"]
    assert "<h2>Subtítulo</h2>" in corpo["content"] and "<strong>forte</strong>" in corpo["content"]
    assert corpo["status"] == "publish" and corpo["title"] == "Título" and corpo["excerpt"] == "Resumo"
    assert corpo["categories"] == [12] and corpo["featured_media"] == 77 and corpo["slug"] == SLUG


def test_rascunho_cria_o_post_como_draft(capa):
    http = WpHttpFalso()
    publicar_wp(http, capa, rascunho=True)
    assert http.posts[1][1]["json"]["status"] == "draft"


def test_slug_existente_devolve_o_link_sem_criar_midia_nem_post(capa):
    http = WpHttpFalso(existentes=[{"link": "https://site.com/ja-existe/", "status": "publish"}])
    assert publicar_wp(http, capa) == "https://site.com/ja-existe/"
    assert http.posts == []
    params = http.gets[0][1]["params"]
    assert params["slug"] == SLUG and params["status"] == "publish,draft,future,pending"


@pytest.mark.parametrize("status", ["draft", "future", "pending"])
def test_slug_ocupado_por_post_nao_publicado_falha_na_publicacao_real(capa, status):
    http = WpHttpFalso(existentes=[{"link": "https://site.com/?p=9", "status": status}])
    with pytest.raises(ArtigoFalhou, match="não publicado"):
        publicar_wp(http, capa)
    assert http.posts == []


def test_slug_ocupado_por_rascunho_devolve_o_link_no_ensaio(capa):
    http = WpHttpFalso(existentes=[{"link": "https://site.com/?p=9", "status": "draft"}])
    assert publicar_wp(http, capa, rascunho=True) == "https://site.com/?p=9"


def test_timeout_vira_artigo_falhou_sem_vazar_a_senha(capa):
    with pytest.raises(ArtigoFalhou) as e:
        publicar_wp(WpHttpFalso(excecao=TimeoutError(f"estourou {SENHA}")), capa)
    assert SENHA not in str(e.value) and str(e.value).startswith("Publicação do artigo falhou")


def test_resposta_sem_link_vira_artigo_falhou(capa):
    with pytest.raises(ArtigoFalhou, match="link"):
        publicar_wp(WpHttpFalso(resposta_post={"id": 5}), capa)


def test_status_inesperado_vira_artigo_falhou_sem_vazar_a_senha(capa):
    with pytest.raises(ArtigoFalhou, match="403") as e:
        publicar_wp(WpHttpFalso(status_post=403), capa)
    assert SENHA not in str(e.value)


def test_requisicao_ao_wordpress_leva_user_agent_de_navegador_e_basic_auth(capa):
    http = WpHttpFalso(corpo_get="Título")
    publicar_wp(http, capa)
    novo_wp(http).responde(LINK, "Título")
    for _, args in http.posts + http.gets:
        assert args["headers"]["User-Agent"] == USER_AGENT_NAVEGADOR
    for _, args in http.posts:
        assert args["auth"] == ("autora", SENHA)


def test_repr_do_wordpress_mostra_a_base_e_nao_a_senha():
    texto = repr(novo_wp(WpHttpFalso()))
    assert texto.startswith("WordPress(") and "site.com" in texto and SENHA not in texto and "autora" not in texto


def responde(corpo, status=200, titulo="Meu Título"):
    return novo_wp(WpHttpFalso(corpo_get=corpo, status_get=status)).responde(LINK, titulo)


def test_responde_aceita_titulo_texturizado_pelo_wordpress():
    pagina = "<h1>Não é o &#8220;fim&#8221; &#8211; é o d&#8217;ali&#8230;</h1>"
    assert responde(pagina, titulo='Não é o "fim" - é o d\'ali...') is True


def test_responde_aceita_titulo_com_caracteres_tipograficos_no_proprio_titulo():
    assert responde("<h1>Pedro 3 x 1 Lia - \"ok\"</h1>", titulo="Pedro 3 × 1 Lia — “OK”") is True


def test_responde_aceita_so_o_canonical_para_a_mesma_url_ignorando_barra_final():
    pagina = '<head><link rel="canonical" href="https://site.com/post-x" /></head>outro título'
    assert responde(pagina) is True
    assert responde("<link href='https://site.com/post-x/' rel='canonical'>") is True


def test_responde_recusa_canonical_de_outra_url():
    assert responde('<link rel="canonical" href="https://site.com/outro/">') is False


def test_responde_recusa_200_sem_titulo_nem_canonical():
    assert responde("<h1>Página de erro amigável</h1>") is False


def test_responde_recusa_status_diferente_de_200_mesmo_com_titulo():
    assert responde("<h1>Meu Título</h1>", status=404) is False


@pytest.mark.parametrize("url_final", ["https://site.com/", "https://site.com/blog/"])
def test_responde_recusa_redirecionamento_para_outro_endereco(url_final):
    http = WpHttpFalso(corpo_get="<h1>Meu Título</h1>", url_final=url_final)
    assert novo_wp(http).responde(LINK, "Meu Título") is False


def test_responde_aceita_url_final_igual_sem_a_barra():
    http = WpHttpFalso(corpo_get="<h1>Meu Título</h1>", url_final=LINK.rstrip("/"))
    assert novo_wp(http).responde(LINK, "Meu Título") is True


def test_responde_e_falso_quando_a_requisicao_cai():
    assert novo_wp(WpHttpFalso(excecao=TimeoutError("x"))).responde(LINK, "T") is False

# Rotina diária de vídeo de notícias

Todo dia a rotina escolhe uma notícia, escreve o roteiro com o modelo da Anthropic, confere tudo em travas
automáticas, gera um vídeo vertical (1080x1920, 30 fps, seis telas; até 45 s com narração, 25,6 s sem ela),
manda a prévia pelo Telegram e publica no TikTok, no Instagram e no Facebook pelo Buffer. Sábado é dia de artigo
do blog (perene); domingo é o resumo da semana, que também vira artigo no WordPress. Todo horário é de
America/Sao_Paulo.

## O dia, hora a hora

| Hora | O que acontece |
|---|---|
| 7h30 | o preparo começa (notícia, roteiro, travas, vídeo, áudio) |
| 8h | a prévia chega no Telegram; se o preparo terminar depois, ela sai assim que fica pronta |
| até 11h | erro inesperado no preparo (rede, API do modelo) tenta de novo a cada 15 minutos, no máximo 3 tentativas por dia (a contagem fica no registro e sobrevive a reinício); você recebe um aviso na primeira falha e outro se a rotina desistir. O aviso traz a mensagem da falha (sem caminhos de arquivo, cortada em 200 caracteres), seja ela prevista (Chrome que não abre) ou não. Se o roteiro já passou nas travas, a nova tentativa retoma do vídeo, sem chamar o modelo de novo |
| 11h e 12h | lembretes, só em pauta sensível ainda sem resposta |
| 12h | publica (o vídeo; no domingo, primeiro o artigo) |
| 13h | corte: o que não saiu fica sem post |
| 13h10 | um passo que só chega depois disto não publica mais nada no dia; uma chamada ao Buffer já começada segue até o fim |

Se a notícia do dia não passar nas travas, o dia não se perde: entra um artigo do blog como **conteúdo de
reserva**, e a prévia diz que é reserva e por quê. Se nenhuma notícia servir, entra o perene do mesmo jeito.

## Como a aprovação funciona

A prévia traz o vídeo, a legenda com a fonte e três botões:

- **Aprovar:** o vídeo sai às 12h (aprovado entre 12h e 13h, sai na hora).
- **Trocar pauta:** "esta notícia não, outra sim". A notícia é descartada e a rotina procura outra, primeiro no
  tema do dia e depois nos outros; antes da prévia nova chega a mensagem "Trocando a pauta. Mando a nova prévia em
  alguns minutos.". Se nenhuma outra notícia servir, entra um artigo do blog como conteúdo de reserva, e a prévia
  avisa; se nem isso houver, o dia fica sem post e você recebe o motivo. Vale no máximo duas vezes por dia, à parte
  dos dois ajustes; na terceira você recebe "Já troquei a pauta duas vezes hoje. Vale a última prévia que você
  recebeu.". Trocar depois de Aprovar vale, e a aprovação cai: a prévia nova segue as regras de novo. No sábado o
  botão troca para o próximo artigo do blog. O resumo de domingo não tem esse botão.
- **Vetar:** "hoje não sai nada". O dia fica sem post. Vetar vale em qualquer prévia do dia, mesmo numa antiga;
  nesse caso a notícia que fica recusada é a daquela prévia, não a que entrou numa troca depois e você não viu.

- **Dia comum:** se você não responder, o vídeo sai às 12h. Um texto qualquer é um pedido de ajuste da mesma
  notícia (o vídeo é refeito, no máximo duas vezes, e a nova prévia chega em seguida). Depois de um ajuste, sem
  resposta, a prévia nova sai 15 minutos depois de chegar, nunca antes das 12h, e no máximo às 13h (a espera que
  passaria das 13h termina às 13h).
- **Depois de trocar a pauta,** a notícia nova é uma que você ainda não viu, então ela só sai em silêncio se a
  prévia chegou de fato e você teve os 15 minutos inteiros para responder (nunca antes das 12h). Se os 15 minutos
  passarem das 13h, ela só sai com o seu Aprovar, dado até as 13h: na prática, trocar a pauta depois de umas
  12h40 exige aprovar a nova. Se a prévia nova não chegar até as 13h, o dia fica sem post. Se a rotina reiniciar
  enquanto mandava essa prévia, ela não conta como entregue: a rotina avisa e manda de novo (pode chegar duas
  vezes; os botões das duas valem igual).
- **Prévia antiga:** Aprovar ou Trocar pauta numa prévia que já foi substituída recebe "Esta prévia foi
  substituída. Aguarde a nova." e não vale.
- **Pauta sensível:** a prévia começa com "Pauta sensível: só publico com o seu Aprovar." e diz o motivo. É
  sensível a notícia em que o centro é acusação, processo, investigação, punição, ou falha e incidente de
  segurança de empresa, órgão ou pessoa com nome. Na dúvida, a rotina trata como sensível. Nesses dias o
  silêncio **não** publica:
  - aprovou antes das 12h, sai às 12h; aprovou entre 12h e 13h, sai na hora;
  - sem Aprovar até as 13h, o dia fica sem post e você recebe "Hoje não publiquei: a pauta era sensível e a
    prévia ficou sem aprovação até as 13h.";
  - se ainda não respondeu, chegam lembretes às 11h e às 12h;
  - se pediu ajuste ou trocou a pauta, a prévia nova precisa de um Aprovar novo (o da prévia antiga não vale);
  - Vetar continua valendo, e um dia sensível sem post não conta para a pausa automática.
- Quem marca a pauta: a escolha da notícia pelo modelo e uma lista de palavras conferida no título e no começo
  da matéria; basta um dos dois dizer que é sensível. O resumo de domingo é sensível se alguma das notícias dele
  for, e isso vale também para a versão refeita: se o ajuste trocar uma notícia por uma sensível, a prévia nova
  avisa e só sai com Aprovar. Uma vez sensível, o ajuste não tira a marca. A troca de pauta é diferente: a
  notícia nova é avaliada do zero, e uma pauta sensível trocada por uma comum volta a sair em silêncio. O vídeo de
  artigo do blog nunca é sensível.
- **O que você recusou não volta.** Notícia vetada, trocada, que ficou sem aprovação ou que não passou nas
  travas não é escolhida de novo por 7 dias. Artigo do blog vetado ou trocado nunca mais vira vídeo; artigo que
  não passa nas travas sai da fila depois de duas tentativas em dias diferentes.

O Telegram não informa a hora em que um botão foi tocado; a rotina usa a hora em que começou a ler as respostas.
Por isso um Aprovar tocado até cerca de meio minuto depois das 13h pode ainda ser aceito.

`python -m rotina servir --help` repete este resumo.

## Domingo

O resumo junta as notícias publicadas de segunda a sexta. O artigo vai na prévia, inteiro, numa mensagem à
parte, e termina com a seção **Fontes**, montada pelo código (não pelo modelo): o veículo e o link de cada
notícia. O WordPress deste site corrompe o caractere "&", então um link com "&" vira sempre o endereço do veículo
(esquema e domínio): cortar a parte depois do "?" podia apontar outra página. Aspas, "<" e ">" dentro de um link
são codificados por porcento e nunca voltam como motivo ao modelo. Veículo com "&" no nome aparece pelo domínio. O artigo também
não pode ter "<" nem ">" no meio do texto (o blog os transforma em código); a trava avisa o modelo antes da
prévia, com a mesma regra que o publicador aplica.

## Instalação

Dependências de sistema (a rotina confere todas ao subir e diz o que falta):

- Python 3.11 ou 3.12;
- Google Chrome ou Chromium: no macOS o instalado em /Applications é achado sozinho; no servidor, aponte
  `CHROME_PATH` para o executável. `CHROME_ARGS` leva argumentos extras, separados por espaço (no contêiner,
  por exemplo, `--no-sandbox`). Ao subir, a rotina abre o Chrome de verdade uma vez, numa página em branco, e não
  sobe se ele não abrir;
- Node 22.12 ou mais novo, com `npm ci` rodado nesta pasta (instala o puppeteer-core do package-lock);
- ffmpeg e ffprobe 4.4 ou mais novos.

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm ci
cp .env.example .env   # e preencha
```

## Arquivos fora do git

| Arquivo | De onde vem |
|---|---|
| `.env` | cópia de `.env.example`, com as chaves que a dona fornece; nunca vai para o git |
| `termos-proibidos.txt` | lista da dona, uma expressão por linha; ausente ou vazio, a rotina não sobe |
| `trilhas/*.mp3` | trilhas licenciadas na conta da dona: `ia`, `sites`, `ecommerce`, `tecnologia`, `perene`, `resumo` e `padrao` (a reserva de todas); sem nenhum mp3, com o áudio ligado, a rotina não sobe |
| `dados/` | criada pela rotina (ou a pasta de `PASTA_DADOS`): `registro.db` (o que aconteceu em cada dia), os vídeos de cada dia e o cache da fala |
| `amostras/` | criada por `python -m rotina amostra` |
| `node_modules/`, `.venv/` | `npm ci` e o ambiente virtual |

## Ensaio, passo a passo

`ENSAIO=1` é o padrão: só `ENSAIO=0`, escrito de propósito, publica de verdade. No ensaio a rotina faz tudo
igual (prévia, respostas, travas), mas o Buffer recebe um rascunho agendado para daqui a um ano, apagado em
seguida, e o artigo de domingo vai ao WordPress como rascunho. Nada vai ao ar; o vídeo é enviado ao R2.

1. Preencha `.env` e ponha `termos-proibidos.txt` e as trilhas no lugar.
2. Gere uma amostra e assista: `python -m rotina amostra AAAA-MM-DD` (vídeo, capa e legendas em `amostras/`,
   sem Telegram e sem publicar).
3. Suba com `ENSAIO=1`: `python -m rotina servir`. Se faltar algo, a rotina não sobe e lista o que falta.
4. Responda às prévias como faria de verdade, inclusive com Vetar, Trocar pauta e pedido de ajuste, por uma semana
   inteira: no ensaio o domingo resume os dias ensaiados, então o resumo e o artigo também são exercitados.
5. A cada publicação chega a mensagem "Ensaio: nada foi ao ar.", com as redes que aceitaram o rascunho.
6. Para publicar de verdade, pare a rotina, troque para `ENSAIO=0` e suba de novo.

**O que o ensaio grava, e o que não vale depois.** Fica no registro cada dia, como `ENSAIADO` (nunca `PUBLICADO`):
um dia ensaiado não conta como notícia usada, não entra no resumo de uma semana de produção e a matéria dele pode
voltar. As recusas (Vetar, Trocar pauta, sem aprovação, reprovação nas travas) também ficam gravadas, marcadas como
de ensaio: valem só enquanto `ENSAIO=1` e não tiram notícia nem artigo da fila de produção. O que o ensaio gasta e
deixa fora do registro não se desfaz: os vídeos enviados ao R2 ficam lá, o rascunho do artigo de domingo fica no
WordPress, e a narração e as chamadas ao modelo contam na ElevenLabs e na Anthropic como as de qualquer dia.

## No servidor

A rotina roda num contêiner (`Dockerfile`, `compose.yaml`), sem porta publicada, numa rede só dela. O compose já
traz `ENSAIO=1`, `TZ`, `CHROME_PATH` e `CHROME_ARGS`; o `.env` leva só as chaves. Os dados (registro, vídeos do dia,
cache da fala) moram no volume `mff-rotina-videos-dados`; `trilhas/` e `termos-proibidos.txt` ficam na pasta e entram
no contêiner só para leitura. Na pasta `rotina-videos/` do servidor, com `.env`, `trilhas/` e
`termos-proibidos.txt` no lugar:

```
docker compose up -d --build            # constrói a imagem e sobe; se faltar algo, o contêiner reinicia e o log diz o quê
docker compose logs -f --tail 100       # acompanha o log (a rotina grava o que fez, nunca o texto das suas mensagens)
docker compose stop                     # para (o dia retoma de onde parou ao subir)
docker compose exec rotina python -m rotina despausar   # tira a pausa automática
docker compose run --rm rotina python -m rotina amostra AAAA-MM-DD --pasta /dados/amostras   # vídeo de teste, sem publicar
```

**Antes do primeiro `up`, crie `.env`, `termos-proibidos.txt` e `trilhas/*.mp3`.** Se o arquivo de termos não existir,
o Docker cria uma *pasta* com esse nome no lugar dele: a rotina avisa ("é uma pasta, não um arquivo"), e o conserto é
apagar a pasta e criar o arquivo. O arquivo de termos entra no contêiner como arquivo único: depois de editá-lo, rode
`docker compose restart` (um editor que troca o arquivo por outro, em vez de gravar nele, deixa o contêiner vendo o
antigo até reiniciar). Os temporários do vídeo (quadros, perfil do Chrome) ficam em `/dados/tmp` e são apagados a
cada partida.

Se a rotina não subir por falta de chave, arquivo ou Chrome, o log traz a lista do que falta. "O Chrome não abriu"
quase sempre é `CHROME_ARGS` sem `--no-sandbox`. **Não há verificação de saúde**: um contêiner em laço de reinício
(porque a partida falha) só aparece em `docker compose ps` (estado `Restarting`) e no log; olhe ali depois de subir.

**Suíte rápida dentro da imagem.** Os testes não vão na imagem e o `.env` real não deve entrar neles, então use
`docker run` (sem `env_file`), montando só os testes. `tests/test_imagem.py` fica de fora: ele lê o `Dockerfile` e o
`compose.yaml`, que não estão na imagem.

```
docker run --rm -v "$PWD/tests:/app/tests:ro" -v "$PWD/pytest.ini:/app/pytest.ini:ro" mff-rotina-videos:latest \
  python -m pytest -q -p no:cacheprovider --ignore=tests/test_imagem.py
```

Resultado esperado: tudo verde, perto de 109,5 mil `passed` (a suíte local menos os de `test_imagem.py`), sem
`failed` nem `error`. Na máquina de desenvolvimento, `test_imagem.py` roda com o resto.

**Backup.** O que não se refaz é o `registro.db` (o que foi publicado, as recusas, a pausa). Cópia para fora do
volume, sem parar a rotina (o `backup` do SQLite copia um banco consistente):

```
docker compose exec rotina python -c "import sqlite3; o = sqlite3.connect('/dados/registro.db'); o.backup(sqlite3.connect('/dados/backup.db'))"
docker cp mff-rotina-videos:/dados/backup.db ./registro-$(date +%F).db
docker compose exec rotina rm /dados/backup.db
```

### Ensaio de três dias

1. Suba como acima, com `ENSAIO=1` (já é o do compose). No primeiro log, procure "rotina no ar (ensaio=True)".
2. Dia 1: às 8h a prévia chega no Telegram. Aprove uma, ou deixe passar do meio-dia sem responder. Às 12h chega
   "Ensaio: nada foi ao ar.", com as redes que aceitaram o rascunho; confira no Buffer que nada ficou agendado.
3. Dia 2: vete a prévia e depois, em outro dia, peça um ajuste por texto: o vídeo é refeito e a nova prévia chega.
4. Dia 3: deixe uma prévia sem resposta até as 12h e confira que ela "publica" em ensaio. Veja `docker compose
   logs` dos três dias: nenhum erro inesperado, e nenhum aviso de falha do Telegram ou do preparo.
5. Para valer de verdade: edite `ENSAIO: "0"` em `compose.yaml` (decisão da dona) e rode `docker compose up -d`.

### Produção ligada

A produção está ligada desde 2026-11-23 por um `compose.override.yaml` no servidor, com `ENSAIO: "0"`; o
`compose.yaml` do repositório continua em ensaio. Para voltar ao ensaio, apague esse arquivo no servidor e rode
`docker compose up -d`.

## Fontes das notícias

`fontes.py` lê fontes oficiais e imprensa especializada de empresas dos EUA, cada fonte com itens das últimas 72 horas
e páginas com texto; duas exceções à regra das 72 horas, declaradas no arquivo: Google Search Central e Stripe, que
publicam uma vez por semana. O que não é notícia sai em quatro camadas, todas com os dados em `fontes.py`:
marcadores de patrocínio (`presented by`, `sponsored by`, `sponsor content`, `in partnership with`, `paid post`) no
título, no resumo e no autor do feed e no texto inteiro da página, para toda fonte; título de oferta, review ou webinar do
próprio veículo, por veículo (`NAO_E_NOTICIA_NO_TITULO`); aviso de afiliado na página; e a assinatura de fornecedor
no HTML do Hacker News, que assina a matéria da redação com o repórter e a de fornecedor com "The Hacker News" (feed
e texto extraído não distinguem). No Search Engine Journal, coluna de autor que não é da casa (`dc:creator`; o
crédito "via @autor" do título é o segundo sinal) não entra. Matéria com menos de `MIN_CARACTERES_DA_MATERIA`
(1.200) caracteres vale como página ilegível, e a lista que vai ao modelo tem no máximo `MAX_POR_FONTE` (2) itens por
fonte por rodada (`coleta._equilibrar_por_fonte`; o que passa do teto fica para a rodada seguinte). Veículo com
opinião política misturada à tecnologia sai da lista (foi o caso do Computerworld); a opinião que sobra em feed de
tecnologia é barrada pela regra de escolha (`roteiro.REGRA_SEM_POLITICA`), que depende do modelo. A matéria vem em
inglês e o vídeo sai em português: nomes próprios e valor em dólar não são traduzidos nem convertidos
(`REGRA_DE_IDIOMA`), lei ou decisão de órgão americano é dita como dos Estados Unidos (`REGRA_DE_ORGAO_DOS_EUA`), e a
escolha só aceita pauta de tecnologia digital para empresa (`REGRA_DE_NICHO`). A rede de pauta sensível lê palavras em
português e em inglês.

## Como parar e voltar

- **Parar:** encerre o processo (Ctrl+C, ou pare o contêiner). Ao voltar, a rotina retoma o dia de onde
  parou; nunca repete uma publicação já tentada, e o que ficou no meio vira aviso, não nova tentativa. Dias em
  que ela ficou fora do ar viram um aviso só. Se voltar depois das 13h, o dia fica sem post.
- **Pausa automática:** dois dias seguidos sem conseguir entregar a prévia, a rotina publica o do dia e se
  pausa. Pausada, ela manda uma mensagem por dia às 8h: "A rotina está pausada desde DD/MM. Para voltar:
  `python -m rotina despausar`." Despausar no meio do dia vale a partir do dia seguinte (o dia de hoje já foi
  registrado como pausado).

```
python -m rotina servir                            # laço do dia
python -m rotina amostra AAAA-MM-DD [--pasta DIR]  # vídeo e legendas numa pasta, sem publicar
python -m rotina despausar                         # tira a pausa automática
```

## Áudio

A narração (voz da ElevenLabs) lê a linha principal de cada cena; a trilha fica por baixo (volume 0,14 sob a fala).
Siglas com forma falada natural (EUA, US, UK, UE, FAQ) vêm de `config.PRONUNCIA`; a tela não muda. Se a fala falha, o
vídeo sai só com a trilha; se a trilha falha, sai mudo; em qualquer queda a prévia diz o motivo. Uma fala já paga
é reaproveitada se o vídeo for refeito no mesmo dia. `AUDIO=0` desliga fala e trilha e devolve o vídeo mudo de
25,6 s. Sem `ELEVENLABS_API_KEY`, o vídeo sai só com a trilha.

## Modelo

`MODELO` troca o modelo da Anthropic (o padrão mora em `config.py`). Só troque depois de provar com uma chamada
real que o modelo novo aceita a saída por ferramenta forçada sem parâmetro de thinking: a regra muda de modelo
para modelo, e a falha só aparece em produção.

## Vídeos no R2

`R2_URL_PUBLICA` é o endereço público do próprio bucket (`https://pub-….r2.dev`), não um domínio nosso: em
2026-11-23 o Buffer recusou o vídeo servido pelo domínio próprio ("Video could not be read from its URL") e aceitou
o mesmo arquivo pelo endereço do bucket. Um HEAD com resposta 200 não prova que o Buffer consegue ler.

Os vídeos enviados ao R2 ficam lá: não há expurgo automático. Apagar arquivos do bucket é decisão da dona,
ainda não tomada.

## Módulos

- `config.py`: horários, limites, agenda da semana, constantes de áudio, de pauta e de partida, leitura do
  ambiente.
- `modelos.py`: tipos compartilhados (Noticia, Roteiro, Resumo), FalhaPrevista e a forma de um erro ir ao log.
- `fontes.py`: a lista fechada de veículos e feeds, por tema.
- `coleta.py`: lê os feeds e devolve as notícias candidatas, sem as publicadas e as recusadas.
- `delimitacao.py`: marca texto de terceiros como dado dentro do pedido ao modelo.
- `roteiro.py`: pede ao modelo a escolha, o roteiro e o resumo, com reparo de tamanho e retorno das travas.
- `travas.py`: as conferências determinísticas (limites, números, cópia, marca, termos, forma do artigo).
- `fidelidade.py`: o juiz de fidelidade, uma chamada por campo, com a citação conferida pelo código.
- `reparo.py`: reescreve só os campos que o juiz ou a trava de cópia reprovaram.
- `pauta.py`: a marca de pauta sensível (modelo ou lista de palavras) e a leitura dela no registro.
- `artigo_do_blog.py`: a seção de fontes do artigo, o HTML e a validação única do que o WordPress aceita.
- `legendas.py`: a legenda de cada rede, com as linhas de fonte.
- `narracao.py`: o texto falado de cada cena, a fala da ElevenLabs por bloco e a escada de velocidade.
- `mixagem.py`: mistura fala e trilha com o ffmpeg e mede duração e volume.
- `audio.py`: decide o degrau do áudio do dia e as exigências da conferência do vídeo.
- `video.py`: monta as páginas dos moldes (`moldes/`), chama `captura.mjs` e confere o vídeo.
- `captura.mjs`: fotografa a página quadro a quadro no Chrome e monta o mp4 com o ffmpeg.
- `preparo.py`: monta o conteúdo do dia (notícia, reserva, perene ou resumo), o vídeo e o texto da prévia.
- `montagem.py`: grava no registro o preparo, cada refazimento e cada troca de pauta, com as recusas e a marca
  da versão.
- `aprovacao.py`: a máquina de estados das respostas (botões e ajuste), da troca de pauta, da espera, do corte e da
  pauta sensível; pura.
- `publicacao.py`: repete as travas, publica o artigo, hospeda o vídeo e chama o Buffer uma vez.
- `publicadores.py`: os clientes do Buffer, do R2 e do WordPress.
- `telegram.py`: o cliente do Telegram e a tradução das respostas em eventos.
- `avisos.py`: avisos pelo Telegram, com o e-mail do Resend quando ele falha ou quando pedido.
- `retomada.py`: recupera o dia depois de uma interrupção e fecha os dias que não podem seguir.
- `registro.py`: o SQLite do que aconteceu em cada dia, das recusas e do estado da rotina.
- `chamadas.py`: anota as chamadas ao modelo nas amostras.
- `partida.py`: a conferência de partida (arquivos, programas, Chrome e ambiente).
- `rotina.py`: o laço do dia; `cli.py`: a linha de comando e as dependências reais.

## Testes

```
.venv/bin/python -m pytest            # a suíte rápida; os de integração (vídeo de verdade) ficam fora
```

# Imagem da rotina diária de vídeos: Python 3.11, Node 22, Chromium e ffmpeg, para rodar como usuário sem privilégio.
# Consome requirements.txt, package.json e package-lock.json, os módulos .py, captura.mjs e moldes/ (o resto fica
# fora da imagem: .dockerignore). Chaves, trilhas, termos e dados entram na execução, pelo compose.yaml.
# Expõe a imagem que roda `python -m rotina` (o comando é do compose.yaml); o volume de dados fica em /dados.

# O Debian estável traz Node anterior ao 22.12 que o puppeteer-core exige: as dependências do Node saem da imagem
# oficial, na mesma série do Debian da imagem final, e só o binário `node` e o node_modules passam adiante.
FROM node:22-trixie-slim AS dependencias-do-node
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev

# Mesma série do Python do ambiente local (3.11). Tag flutuante no patch de propósito: recebe correção de segurança.
FROM python:3.11-slim-trixie

# Chromium e ffmpeg dos pacotes da distribuição (a rotina confere as versões ao subir). tzdata para o TZ valer no
# sistema (hora do log); fonts-liberation é a reserva do Chrome, as fontes do vídeo vão em moldes/fontes.
RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium ffmpeg tzdata fonts-liberation ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Sem .pyc (o código é só de leitura) e sem buffer (o log do contêiner sai na hora).
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PASTA_DADOS=/dados \
    CHROME_PATH=/usr/bin/chromium

# O volume de dados nasce com o dono certo: um volume nomeado novo herda o dono desta pasta.
RUN useradd --create-home --uid 10001 rotina \
    && mkdir /dados \
    && chown rotina:rotina /dados

WORKDIR /app

# Dependências antes do código: mudar um módulo não refaz o pip nem o npm.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=dependencias-do-node /usr/local/bin/node /usr/local/bin/node
COPY --from=dependencias-do-node /app/node_modules ./node_modules

# Arquivo por arquivo, não `COPY . .`: o que não é código nunca entra por descuido (o .dockerignore é a segunda trava).
COPY *.py captura.mjs package.json ./
COPY moldes ./moldes

USER rotina

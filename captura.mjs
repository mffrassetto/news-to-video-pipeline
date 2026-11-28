// Fotografa uma página HTML com cenas animadas em CSS e monta o vídeo vertical, ou
// fotografa a página inteira como imagem (capa). Também mede se o texto cabe em cada tela.
// Consome: o Chrome indicado em CHROME_PATH (com os argumentos extras de CHROME_ARGS), o ffmpeg do PATH e a
// página gerada por video.py.
// Expõe: node captura.mjs <pagina.html> <saida.mp4> <pasta-de-quadros> <relatorio.json>
//        node captura.mjs <pagina.html> --imagem <largura>x<altura> <saida.jpg>

import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import puppeteer from 'puppeteer-core';

const LARGURA = 1080;
const ALTURA = 1920;
const FPS = 30;
const QUALIDADE_JPEG = 92;
// Meio pixel de folga: o arredondamento do layout não deve reprovar um texto que cabe.
const FOLGA_PX = 0.5;

const USO = 'Uso: node captura.mjs <pagina.html> <saida.mp4> <pasta-de-quadros> <relatorio.json>\n'
  + '     node captura.mjs <pagina.html> --imagem <largura>x<altura> <saida.jpg>';

function falhar(mensagem) {
  console.error(mensagem);
  process.exit(1);
}

// O Chrome vem de fora porque o Playwright não baixa Chromium compatível com o macOS
// da máquina de desenvolvimento e o contêiner de produção instala o dele.
function caminhoDoNavegador() {
  const caminho = process.env.CHROME_PATH;
  if (!caminho) falhar('CHROME_PATH não definido: aponte para o executável do Chrome.');
  return caminho;
}

// Argumentos extras do Chrome, separados por espaço (CHROME_ARGS; vazio por padrão). No contêiner o Chrome
// costuma precisar de --no-sandbox ou --disable-dev-shm-usage; quem decide é quem monta o contêiner.
function argumentosDoNavegador() {
  return (process.env.CHROME_ARGS || '').split(/\s+/).filter(Boolean);
}

// Avança as animações para um instante exato, em vez de gravar em tempo real:
// assim nenhum quadro é perdido e o corte do loop cai sempre no mesmo ponto.
function posicionarCena(indice, milissegundos) {
  document.querySelectorAll('.cena').forEach((cena, i) => {
    cena.classList.toggle('ativa', i === indice);
  });
  document.getAnimations().forEach((animacao) => {
    animacao.pause();
    animacao.currentTime = milissegundos;
  });
}

// Roda dentro da página, com a cena já ativa e no instante 0. A área segura é a caixa
// de conteúdo da cena (a cena menos o padding); o rodapé divide essa caixa com o texto.
function medirEstouro(indice, folga) {
  const cena = document.querySelectorAll('.cena')[indice];
  const estilo = getComputedStyle(cena);
  const caixa = cena.getBoundingClientRect();
  const area = {
    topo: caixa.top + parseFloat(estilo.paddingTop),
    base: caixa.bottom - parseFloat(estilo.paddingBottom),
    esq: caixa.left + parseFloat(estilo.paddingLeft),
    dir: caixa.right - parseFloat(estilo.paddingRight),
  };
  const rodape = cena.querySelector('.rodape').getBoundingClientRect();
  let estoura = rodape.bottom > area.base + folga;
  const percorredor = document.createTreeWalker(cena, NodeFilter.SHOW_TEXT);
  for (let no = percorredor.nextNode(); no; no = percorredor.nextNode()) {
    if (!no.textContent.trim() || no.parentElement.closest('.rodape')) continue;
    const intervalo = document.createRange();
    intervalo.selectNodeContents(no);
    for (const r of intervalo.getClientRects()) {
      const fora = r.left < area.esq - folga || r.right > area.dir + folga
        || r.top < area.topo - folga || r.bottom > Math.min(area.base, rodape.top) + folga;
      estoura = estoura || fora;
    }
  }
  return estoura;
}

async function relatarEstouro(tela, caminhoRelatorio) {
  const total = await tela.$$eval('.cena', (cenas) => cenas.length);
  const relatorio = [];
  for (let indice = 0; indice < total; indice += 1) {
    await tela.evaluate(posicionarCena, indice, 0);
    const estoura = await tela.evaluate(medirEstouro, indice, FOLGA_PX);
    relatorio.push({ tela: indice + 1, estoura });
  }
  writeFileSync(caminhoRelatorio, JSON.stringify(relatorio, null, 2));
}

async function capturarQuadros(tela, pastaQuadros) {
  const duracoes = await tela.$$eval('.cena', (cenas) => cenas.map((c) => Number(c.dataset.duracao)));
  let quadro = 0;
  for (const [indice, duracao] of duracoes.entries()) {
    const total = Math.round(duracao * FPS);
    for (let n = 0; n < total; n += 1) {
      await tela.evaluate(posicionarCena, indice, (n / FPS) * 1000);
      const nome = String(quadro).padStart(5, '0');
      await tela.screenshot({ path: `${pastaQuadros}/q${nome}.png` });
      quadro += 1;
    }
    console.log(`cena ${indice + 1}: ${total} quadros`);
  }
  return quadro;
}

function montarVideo(pastaQuadros, saida) {
  const args = [
    '-y', '-framerate', String(FPS), '-i', `${pastaQuadros}/q%05d.png`,
    '-c:v', 'libx264', '-crf', '18', '-preset', 'slow',
    // yuv420p e faststart: exigidos para o vídeo tocar em celular e em rede social.
    '-pix_fmt', 'yuv420p', '-movflags', '+faststart', saida,
  ];
  const resultado = spawnSync('ffmpeg', args, { stdio: ['ignore', 'ignore', 'inherit'] });
  if (resultado.status !== 0) falhar('ffmpeg falhou ao montar o vídeo.');
}

async function abrirPagina(navegador, pagina, largura, altura) {
  const tela = await navegador.newPage();
  await tela.setViewport({ width: largura, height: altura, deviceScaleFactor: 1 });
  await tela.goto(pathToFileURL(resolve(pagina)).href);
  await tela.evaluate(() => document.fonts.ready);
  return tela;
}

async function gerarVideo(navegador, pagina, saida, pastaQuadros, caminhoRelatorio) {
  rmSync(pastaQuadros, { recursive: true, force: true });
  mkdirSync(pastaQuadros, { recursive: true });
  const tela = await abrirPagina(navegador, pagina, LARGURA, ALTURA);
  await relatarEstouro(tela, caminhoRelatorio);
  const quadros = await capturarQuadros(tela, pastaQuadros);
  montarVideo(pastaQuadros, saida);
  console.log(`${quadros} quadros, ${(quadros / FPS).toFixed(1)} s -> ${saida}`);
}

async function gerarImagem(navegador, pagina, medida, saida) {
  const [largura, altura] = medida.split('x').map(Number);
  if (!largura || !altura) falhar(`Medida inválida: ${medida}`);
  const tela = await abrirPagina(navegador, pagina, largura, altura);
  await tela.screenshot({ path: saida, type: 'jpeg', quality: QUALIDADE_JPEG });
  console.log(`imagem ${largura}x${altura} -> ${saida}`);
}

const [pagina, segundo, terceiro, quarto] = process.argv.slice(2);
const modoImagem = segundo === '--imagem';
if (!quarto) falhar(USO);

const navegador = await puppeteer.launch({
  executablePath: caminhoDoNavegador(), headless: true, args: argumentosDoNavegador(),
});
try {
  if (modoImagem) await gerarImagem(navegador, pagina, terceiro, quarto);
  else await gerarVideo(navegador, pagina, segundo, terceiro, quarto);
} finally {
  await navegador.close();
}

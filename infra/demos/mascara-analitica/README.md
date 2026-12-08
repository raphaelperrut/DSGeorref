# Demonstração da máscara analítica (EPIC-045)

Página única, sem build e sem servidor, para ver a máscara analítica de uma foto e
corrigi-la desenhando polígonos. Ela só lê os arquivos que você abre no navegador e gera
o arquivo de correção (`mask-correction` 1.0.0) que o `ops mask-correct` aplica. Nada sai
do computador; a página não chama nenhuma API (só carrega as fontes do Google, com
fallback para as do sistema).

## Uso

1. Gere a máscara e o preview:
   ```bash
   dsgeorref ops mask-build FOTO.tif --mask-profile PERFIL.json --out mascara
   dsgeorref ops mask-preview mascara --photo FOTO.tif --out preview.png > preview.json
   ```
2. Abra `index.html` no navegador e carregue:
   - `preview.png`;
   - `preview.json`;
   - opcionalmente `mascara/analysis-mask.json`, para ver as frações e o histórico.
3. Escolha a classe (borda vazia, metadado ou terreno) e desenhe os polígonos sobre o
   preview: clique para marcar os vértices; duplo clique ou Enter fecha; Esc cancela;
   Backspace apaga o último vértice.
4. Preencha autor, motivo e data e baixe `correcao.json`. As coordenadas já saem em
   pixels da foto: a página multiplica pela `scale` do relatório do preview.
5. Aplique:
   ```bash
   dsgeorref ops mask-correct mascara --correction correcao.json --out mascara-v2
   ```
   Num corpus, use `--target ID_DO_ALVO` com a pasta do `georef-masks`.

A correção nomeia a versão corrigida pelo SHA-256 (`mask_sha256` do relatório do
preview). Se a máscara mudou desde o preview, o `mask-correct` recusa: gere o preview de
novo.

## Testes

`tests/geo/georeferencing/masking/test_demo_page.py` roda no node a lógica pura da página
(entre os marcadores `// <correction>`) com polígonos desenhados no preview e aplica o
arquivo gerado com o `mask-correct` de verdade.

Cores e fontes seguem o modelo visual do Owner (Space Grotesk e JetBrains Mono, fundo
escuro em grade).

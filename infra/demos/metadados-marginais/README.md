# Demonstração da revisão de metadados marginais (EPIC-048)

Página única, sem build e sem servidor, para conferir o que o OCR leu nas margens de uma
foto, campo por campo, ao lado do recorte de onde veio. Ela só lê os arquivos que você
abre no navegador e gera o arquivo de revisão (`metadata-review` 1.0.0) que o
`ops metadata-review` aplica. Nada sai do computador; a página não chama nenhuma API (só
carrega as fontes do Google, com fallback para as do sistema).

## Uso

1. Corte as regiões das margens e leia-as:
   ```bash
   dsgeorref ops metadata-regions FOTO.tif --mask mascara --out regioes
   dsgeorref ops metadata-extract regioes --out metadados.json
   ```
   Sem Tesseract (ou com `--engine none`), `metadados.json` sai sem campos e com um
   aviso: os campos vêm da sua transcrição, no passo 3.
2. Abra `index.html` no navegador e carregue `metadados.json` e, opcionalmente,
   `regioes/regions.json` e os recortes `regioes/r*.png` (vários de uma vez).
3. Para cada campo: **Aceitar** (só com valor), **Recusar** ou **Corrigir** (digite o
   texto como está na margem: o comando o normaliza e recusa a revisão se ele não couber).
   Acrescente os campos que a leitura não achou.
4. Preencha autor, motivo e data e baixe `revisao.json`. Ela cita a versão pelo SHA-256
   do arquivo que você abriu.
5. Aplique:
   ```bash
   dsgeorref ops metadata-review metadados.json --review revisao.json --out metadados-v2.json
   ```
   Cada revisão é uma versão nova, com a anterior, autor, motivo e data. Para revisar de
   novo, abra a versão nova.

Os metadados nunca mudam o georreferenciamento. Só campos revisados viram metadados de
captura, e só por comando explícito:
```bash
dsgeorref ops metadata-capture metadados-v2.json --out captura.json --scan-dpi 1200
```
Cada versão deixa ao lado o seu `*.publication-request.json`, para o
`ops artifactset-publish`.

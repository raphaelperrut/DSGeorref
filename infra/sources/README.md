# Fontes registradas (BC-005, EPIC-058)

Capacidades de providers reais, no contrato
`contracts/contexts/reference_discovery/geo/gateway-de-fontes/provider-capabilities.schema.json`
(1.1.0). Os dados nunca ficam aqui: só o registro do provider, com licença, direitos e
codificação.

## FathomDEM (`fathomdem/provider-capabilities.json`)

MDT global de 1 segundo de arco, em tiles de 1° em EPSG:4326 com o nome do canto
sudoeste (`s14w048`). As alturas estão em centímetros (`scale` 0,01), com nodata -32768,
sobre o geoide EGM2008 (EPSG:3855). A licença é CC BY-NC-SA 4.0: uso não comercial, e
derivados saem com a mesma licença. O acesso aos arquivos exige pedido (`authorization`
`agreement`); por isso o sistema não baixa o FathomDEM, só lê uma cópia que o Owner já
tem, por um espelho local (decisão D1).

A revisão dos termos vale até `valid_until` (2027-12-12). Depois disso o espelho é
recusado (`license_expired_blocked`) até os termos serem revistos e o arquivo
atualizado.

Indexar a cópia (uma vez; lê todos os bytes para o SHA-256):

```powershell
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
.venv\Scripts\python -m dsgeorref ops source-index E:\fathom `
  --capabilities infra\sources\fathomdem\provider-capabilities.json --class fathomdem-1-arcsec
```

**No Windows com PostGIS instalado:** o instalador do PostGIS pode apontar `PROJ_LIB` (ou
`PROJ_DATA`) para uma base `proj.db` antiga. O sintoma é a mensagem `proj.db contains
DATABASE.LAYOUT.VERSION.MINOR = 2 whereas a number >= 6 is expected`. O índice identifica
o EPSG pelo pyproj, que tem a base própria, mas outras operações do GDAL podem sofrer. Na
sessão do PowerShell, antes dos comandos:

```powershell
Remove-Item Env:PROJ_LIB -ErrorAction SilentlyContinue
Remove-Item Env:PROJ_DATA -ErrorAction SilentlyContinue
```

O índice fica em `E:\fathom\dsgeorref-mirror.json`. Para ler a elevação de uma área (no
CRS de trabalho):

```powershell
.venv\Scripts\python -m dsgeorref ops source-elevation E:\fathom\dsgeorref-mirror.json `
  --bbox 180000 8450000 260000 8560000 --crs EPSG:32723
```

## INPE — Brazil Data Cube (`inpe-bdc/`)

`stac-provider.json` aponta para o STAC do INPE (`https://data.inpe.br/bdc/stac/v1`),
coleção `CB4A-WPM-L4-DN-1` (CBERS-4A WPM nível L4), e toma de cada item só a banda
pancromática `BAND0` (2 m). Os arquivos vêm em UTM/WGS 84, e o sistema aceita os fusos
sobre o Brasil (EPSG:32718 a 32725 e 32618 a 32622).

O INPE informa que as imagens são distribuídas sem restrições de uso ou custos. A licença
fica registrada com esse id e o link do serviço no gov.br, e a atribuição é "CBERS-4A/WPM,
INPE". A revisão dos termos vale até 2027-12-12.

`egress-policy.json` libera só esse provider, só `data.inpe.br`, até 4 GiB por arquivo
(uma `BAND0` tem perto de 2,4 GB) e 2 horas por download.

```powershell
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
.venv\Scripts\python -m dsgeorref ops source-stac infra\sources\inpe-bdc\stac-provider.json `
  --policy infra\sources\inpe-bdc\egress-policy.json `
  --bbox -48.3 -14.0 -47.3 -13.0 --datetime 2025-07-01/2025-07-31
```

Com `--asset ITEM/BAND0 --quarantine PASTA`, o comando baixa a banda e confere o CRS do
arquivo.

Para guardar a auditoria de cada requisição (obrigatória no modo `connected`), acrescente
`--audit ARQUIVO.jsonl`.

## Teste ao vivo (12/12/2026)

`benchmark-epic-058-fontes.json` registra os resultados no PC do Owner:
- **Busca no STAC do INPE:** encontrou 7 cenas.
- **Download da BAND0 pelo STAC:** ~0,3 MB/s, inviável dentro das 2 h da política.
- **Download pelo catálogo do INPE, fora do sistema:** muito mais rápido.
- **Índice do FathomDEM inteiro:** 1784 tiles, 28,6 GB, ~4 min.
- **Elevação da folha MI 1991:** 0,8 s.


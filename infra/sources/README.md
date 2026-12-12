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
.venv\Scripts\python -m dsgeorref ops source-index E:\fathom `
  --capabilities infra\sources\fathomdem\provider-capabilities.json --class fathomdem-1-arcsec
```

O índice fica em `E:\fathom\dsgeorref-mirror.json`. Para ler a elevação de uma área (no
CRS de trabalho):

```powershell
.venv\Scripts\python -m dsgeorref ops source-elevation E:\fathom\dsgeorref-mirror.json `
  --bbox 180000 8450000 260000 8560000 --crs EPSG:32723
```

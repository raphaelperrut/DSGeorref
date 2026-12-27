# ADR-083 — Tela do lote, mapa e fotos de qualquer disco

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (tela "Lote rodando" e rodadas de decisão da SPRINT-009, 26/12/2026; janela de pastas e outros discos, 27/12/2026)
- **Bounded Contexts:** `BC-016` (tela), `BC-010` (lote), `BC-005` (imagem de fundo), `BC-012` e `BC-003` (discos e janela de pastas)
- **Épico:** `EPIC-032` (SPRINT-009, lote 5)

## Contexto

O lote roda por horas (ADR-081), e a tela só dizia "etapa 2 de 6". Escolher a pasta das fotos era uma lista na página, limitada ao disco da saída (ADR-082).

## Decisão

- **Cada lote tem a sua página** (`/lotes/{lotId}`), que serve enquanto ele espera, roda e depois que termina: o número que importa agora, o tempo que falta, as seis etapas com a duração de cada uma e o mapa. Cancelar e Continuar ficam nela, e não mais na lista de projetos.
- **O processamento não mudou.** A tela só lê o que os roteiros já deixam na pasta do lote (`onde/posicoes.json`, `cbers/resumo.json` e a grade de cada GeoTIFF). Nada do mapa vai para o banco.
- **Duas marcas no mapa:** "Lugar provável", o que a busca achou, e "Georreferenciada", a foto que já tem GeoTIFF. O contorno é um retângulo girado: serve para ver, não para medir.
- **O fundo é a imagem de satélite do próprio lote,** feita pelo comando `ops lot-backdrop`: o Landsat nacional primeiro, e as cenas CBERS quando chegam. É feita só quando alguém abre a tela, uma por vez e com prioridade baixa, e fica em `mapa/` na pasta do lote.
- **Um botão troca para o mapa de ruas** (OpenStreetMap), que precisa de internet no computador de quem olha. É a única origem externa permitida às telas, só para imagens, e recebe o endereço do servidor como origem.
- **OpenLayers** (BSD-2-Clause), como manda a ADR-014, carregado só na página do lote.
- **"Escolher pasta" abre a janela do Windows** quando o navegador está no próprio servidor, isto é, quando os dois lados da conexão têm o mesmo endereço. De outro computador, a janela abriria na tela errada; ali continua a lista, agora com todos os discos do servidor.
- **Fotos de outro disco são aceitas.** Os roteiros exigem um disco só, então o servidor copia as fotos para a pasta do lote antes de começar e apaga a cópia quando ele termina, para ou é cancelado. A conta do espaço inclui a cópia, e a tela a diz antes. A pasta da pessoa só é lida.

## Limites

- Endereços de rede sem letra (`\\outro\pasta`) não são aceitos.
- Depois que a cópia é apagada, os registros internos do lote citam um endereço que não existe mais. Continuar o lote copia de novo; rodar à mão um roteiro sobre ele pede as fotos no mesmo disco.
- O servidor precisa estar ligado na sessão de quem usa o computador, como o `iniciar.ps1` faz, para a janela aparecer. Se ela não puder abrir, vale a lista.
- Mapa de calor, filtros guardados e ancoragem pela tela ficaram fora por decisão do Owner (REQ-RMR-002 e REQ-ANC-005 seguem pendentes). REQ-UX-001 inclui a revisão e é provado no lote 8.

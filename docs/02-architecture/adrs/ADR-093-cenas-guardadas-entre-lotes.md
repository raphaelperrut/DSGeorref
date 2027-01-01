# ADR-093 — Cenas guardadas entre lotes

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D1 a D6 em 01/01/2027)
- **Bounded Contexts:** `BC-005` (busca e download das cenas, ADR-047); `BC-013` (o que fica guardado e por quanto tempo); `BC-010` (lotes e telas)
- **Épico:** `EPIC-061` (#668); SPRINT-010
- **Requisito:** `REQ-CAC-001`

## Contexto

Cada lote baixava as cenas de satélite para a própria pasta, mesmo quando outro lote da mesma região já as tinha. Em dois lotes reais de 14 fotos da mesma área, o Landsat (230 MB, uns 7,5 minutos) veio duas vezes, idêntico; uma CBERS leva uns 6 minutos e 2,8 GB.

## Decisão

- **D1, uma pasta:** `cenas-guardadas`, na pasta de saída do servidor. Os arquivos ficam pelo SHA-256, e cada conteúdo uma vez só. Na pasta do lote, a cena é outro nome do mesmo arquivo (hard link): o lote continua completo, e nada ocupa em dobro. Onde o disco não faz isso, o lote recebe uma cópia, e a cena dele não é guardada.
- **D2, a escolha não muda:** a busca escolhe a cena como antes. Só então se olha se o endereço dela já foi baixado. O arquivo só é usado se a política de saída ainda aceita a oferta, se o tamanho é o que o catálogo diz (quando diz) e se o SHA-256, lido de novo, confere. Senão, é baixado. Nenhum problema com as cenas guardadas para um lote.
- **D3, o que entra:** só o que o sistema baixou de um catálogo, e só se o registro de direitos da fonte deixa guardar. A licença fica com o arquivo. Mosaicos, modelo do terreno e pastas informadas por uma pessoa não entram.
- **D4, espaço (lote 2):** sem limite fixo. Se faltar disco, saem sozinhas só as cenas que nenhum lote existente usa, as usadas há mais tempo primeiro. Uma em uso só sai por ordem de uma pessoa.
- **D5, telas (lote 2):** apagar um lote deixa as cenas, e a tela diz quanto fica. A lista das cenas é só para o administrador.
- **D6, o que já existe:** `ops scene-store-adopt` (`infra/server/guardar-cenas.ps1`) guarda as cenas dos lotes já feitos, sem baixar nem copiar. Só entra a que tem o endereço na busca do lote e o SHA-256 que ele registrou. Uma repetida passa a ocupar uma vez só.

## Implementação

- **Lote 1:** contratos em `contracts/contexts/reference_discovery/geo/cenas-guardadas`; `scene_search/storing.py`, usado por `SceneDownloads` quando `DSGEOREF_SCENE_STORE` está definida; o servidor a define em cada lote. Rodando um roteiro à mão, sem ela, nada muda.
- No registro de aquisição, a cena guardada é `provided`, e não `downloaded`: não é uma aquisição nova (ADR-069 D7).
- O tamanho de um lote, ao apagar, não conta mais o que continua no disco com outro nome.

## Limites

- Um arquivo que o provedor trocar sem mudar o endereço nem o tamanho continua sendo o antigo. Para as bandas que o catálogo não mede (as outras bandas do Landsat), nem o tamanho avisa.
- A busca no catálogo continua precisando de internet.
- A estimativa de espaço do começo do lote ainda conta as cenas como se fossem baixadas: erra para mais.

# ADR-077 — Orçamento de recursos e classes de persistência do lote

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1 a D3 e os dois lotes, 25/12/2026)
- **Owner normativo:** `ADR-077`, sob a ADR-050 (materialização), a ADR-027 (retenção) e a ADR-039 (recursos)
- **Bounded Context:** `BC-008` — Mosaico Relativo
- **Relacionadas:** ADR-073 (materialização por tiles), ADR-075 (entrega do lote), ADR-076 (procurar de novo)
- **Requisitos:** `REQ-RMQ-001`, `REQ-RMQ-002`, `REQ-RMQ-004`

## Contexto

Um lote roda por horas e grava dezenas de gigabytes. Até aqui só a materialização do mosaico tinha limite de disco: se o espaço acabasse no meio da cascata, perdia-se a rodada. E nada dizia o que, depois de pronto, ainda serve para alguma coisa.

## Decisão

- **D1, cabe ou não cabe (Owner):** `ops lot-preflight` estima, antes de começar, o que cada etapa grava em cada disco e a memória de cada passo. A conta sai do cabeçalho das fotos e do perfil `orcamento-0.1.0`, com um valor provável e um máximo. O que já está pronto não conta de novo.
  - **Pico, não soma:** o que é apagado no fim de uma etapa não pesa na seguinte.
  - **Não cabe pelo provável:** os roteiros param e dizem quanto falta. `-SeguirMesmoAssim` continua.
  - **Só não cabe pelo máximo:** avisa e segue.
  - **Memória:** recusa se o computador inteiro não tem o provável; se são outros programas que a ocupam, avisa.
  - **Qualidade:** o preflight só admite ou recusa. Nunca propõe resolução menor, menos fotos nem limite mais frouxo.
  - Se a própria conta falhar, o roteiro avisa e o lote segue.
- **D2, classes (Owner):** `ops lot-inventory` diz o que é cada arquivo do lote, pelo catálogo `persistencia-0.1.0`:
  - `authoritative`: a entrega, os pontos e os relatórios; ficam sempre;
  - `needed`: o que alguma etapa ainda pode pedir, no estado em que o lote está;
  - `recomputable`: ninguém pede agora, e o sistema refaz ou baixa de novo, com o custo e o que falta para refazer; só sai por ordem;
  - `disposable`: o que o lote já apaga sozinho no fim;
  - `unknown`: não é de nenhum tipo; ninguém pode apagar.
  - **Estado lido, não perguntado:** enquanto houver foto sem arquivo, as referências são `needed`, porque a busca de novo da ADR-076 as usa. Quando todas estão entregues, viram `recomputable`.
  - **Um arquivo com dois nomes** (as GeoTIFFs da entrega) conta uma vez, e o inventário diz o que apagar um deles devolve de fato.
- **D3, reserva (Owner):** sem limite fixo de disco. Vale o espaço livre menos 10 GB, e `-ReservaGB` muda.
- **D4, limpeza (Owner, lote 2):** `ops lot-clean`, sempre em dois passos, `--preview` e `--accept`; no lote, `lote-limpar.ps1` e `-Valer`.
  - **O que pode sair:** sem pedido, só o `disposable`; o `recomputable`, só por ordem. `authoritative`, `needed` e `unknown` nunca, nem pelo nome.
  - **Só sai a prévia vista:** se o estado do lote, o catálogo ou um dos arquivos mudou, ou se o lote pode estar rodando, nada é apagado.
  - **Quota** (`--free-gb`): do mais barato de refazer ao mais caro; o que precisa ser baixado vai por último. Um arquivo com outro nome não devolve nada e fica.
  - **Fixar** (`--keep`): o que casar com o padrão fica; um padrão que não casa com nada é recusado, para não apagar o que se queria guardar.
  - **Plano para refazer:** em ordem, com a origem antes do que vem dela, também a que já não estava ali.
  - **Última cópia:** se a GeoTIFF de uma foto entregue sumiu da entrega, a da tentativa fica.
  - **Registro:** gravado antes do primeiro arquivo sair e completado no fim.
  - No fim do lote, a cascata e o `lote-completar.ps1` limpam só o descartável, agora por aqui e com registro.

## Medições (25/12/2026)

`infra/benchmarks/mosaics/benchmark-epic-103-orcamento.json`, só com o tamanho dos arquivos que já existiam.

| | AST10-CG, 103 fotos | Piracanjuba, 14 fotos (conferência) |
|---|---|---|
| Entrega, estimada e real | 13,8 e 13,6 GB | 2,08 e 2,06 GB |
| Tudo o que ficou no fim, estimado e real | 23,8 e 23,4 GB | não ficou registrado |
| Mosaico, estimado e real | 0,89 e 0,75 GB | 0,13 e 0,19 GB (máximo de 0,27) |
| Imagens geradas por foto na cascata | 1,5 e 1,8 | não ficou registrado |

Memória, no pico do processo: 2,9 GB no DISK + LightGlue e 3,3 GB no LoFTR; os outros passos ficam abaixo de 0,7 GB.

## Limites

- Os dois lotes são do AST-10, a 600 dpi e com três bandas. Outra coleção pode comprimir de outro jeito.
- Antes da busca, o número de cenas CBERS é suposto pela área das fotos; o máximo é o dobro.
- A memória foi medida no Linux. A da placa de vídeo não entra na conta.
- Um lote parado no meio conta como em andamento, e o que ele usaria continua `needed`.
- A limpeza vê se o lote está rodando pelos comandos do sistema abertos no Windows e pelos arquivos que mudaram nos últimos 10 minutos. Outro computador na mesma pasta escapa da primeira conferência.
- A análise guardada do Brasil é de todos os lotes; apagá-la pelo pedido de um custa a busca seguinte de qualquer outro.
- O `lote-nacional.ps1` ainda apaga direto os mosaicos dos grupos no fim, sem registro.

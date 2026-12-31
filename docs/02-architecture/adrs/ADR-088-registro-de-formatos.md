# ADR-088 — Registro de formatos e lotes antigos

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D1 a D4 em 28/12/2026)
- **Bounded Contexts:** `BC-013` (registro); `BC-006`, `BC-007`, `BC-012` e outros (os formatos)
- **Épico:** `EPIC-105` (#670); SPRINT-010
- **Requisitos:** `REQ-SCM-001` (lote 1) e `REQ-SCM-003` (lote 2)

## Contexto

Um lote fica no disco por anos, e o sistema muda. O registro de compatibilidade que existia cobria 7 contratos da fundação; os formatos da pasta do lote tinham as versões espalhadas pelo código. As telas leem esses arquivos sem conferir a versão: um formato mudado faria o dado sumir da tela sem aviso.

## Decisão

- **D1, desde quando:** o que os lotes da SPRINT-009 têm continua abrindo. É quando surgiram as telas.
- **D2, versão mais nova:** um arquivo da mesma versão principal feito por um sistema mais novo pode ser mostrado, com aviso, e nada é gravado a partir dele. Outra versão principal é recusada.
- **D3, sem conversão no lugar:** o arquivo antigo nunca é reescrito. Refazer cria um novo.
- **D4, atualização em etapas:** versões do sistema convivendo, com troca faseada, são do EPIC-107 (`REQ-UPG-004` e `REQ-UPG-005`).
- **D5, a lista:** `contracts/contexts/artifact_provenance/dat/registro-de-formatos/format-registry.json` diz, de cada formato em disco, onde fica, o schema, quem grava, quem lê e as versões que abrem. Um teste a compara com as constantes do código e com os schemas. Todo schema com versão está nela uma vez, nem que seja para dizer que não fica no lote.
- **D6, o que uma versão gravou não sai:** `releases` guarda as versões gravadas em cada fechamento de sprint. Tirar uma delas das versões lidas faz o registro ser recusado.

## O que a lista encontrou

Conferida com os arquivos de um lote real de 27/12/2026 (36 formas de documento, no Windows):

- o relatório da renderização e o resumo da varredura não tinham schema: agora têm, com as versões que já gravavam;
- o manifesto dos lotes não cumpria o dele: um lote tem uma partição só, e o schema exigia fotos nas três. A exigência passa a valer só para o corpus científico. O leitor já aceitava.

Nenhum arquivo gravado muda com isso.

## Onde o julgamento vale (lote 2)

- **D7, nas telas:** o Resultado olha os arquivos do lote e os de cada foto; o Histórico, só os do lote, para não abrir centenas de arquivos por linha. Vale o pior dos julgamentos. `newer` aparece com aviso e sem o botão de revisar, e o servidor recusa a decisão. `refused` diz que não abre e continua dando os arquivos. Antes, os dois sumiam da tela sem explicação.
- **D8, no banco:** ao ligar e ao instalar, o servidor compara a versão de cada esquema com as migrações que tem. Se uma for desconhecida, ele não liga e não muda nada em nenhum.
- **D9, a entrega refeita:** `pacote.json` passa a `lot-package` 1.2.0, com `previous`: a data e o SHA-256 do pacote que estava no lugar. O `pacote.json` anterior fica em `historico/entregas`. As GeoTIFFs não mudam nem são copiadas de novo: só esse documento se acumula. Uma entrega de versão que este programa não abre não é substituída.

## Limites

- As imagens reduzidas do mapa (`mapa/`) são feitas também para um lote `newer`: são da tela, e não do resultado.
- O aviso do banco só protege a partir desta versão: um programa anterior a ela não tem a conferência.
- Os arquivos sem `schema_version` (resumos de comandos, `pedido.json` do servidor, imagens do mapa) ficam fora da lista.
- As versões do banco seguem nas migrações, e as da API no OpenAPI.

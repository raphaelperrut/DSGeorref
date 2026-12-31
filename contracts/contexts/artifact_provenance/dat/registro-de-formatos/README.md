# Registro de formatos (BC-013, EPIC-105, ADR-088)

`format-registry.json` é a lista única dos formatos que o sistema deixa em disco e que
continuam lá depois de uma atualização. Ele diz, de cada um:

| Campo | O que diz |
|---|---|
| `place`, `files` | onde fica: na pasta do lote, na do servidor ou ao lado das imagens |
| `schema` | o contrato |
| `writer` | a versão gravada hoje e a constante do código que a declara |
| `reads`, `readers` | as versões que ainda abrem e as constantes que as declaram |
| `opened_by_screens` | se as telas abrem este arquivo num lote pronto |

`releases` congela o que cada versão do sistema gravava, desde a SPRINT-009. Uma versão que
está ali nunca sai de `reads`: é o que faz um lote antigo continuar abrindo.

`others` são os schemas que não ficam na pasta de um lote do servidor, com o motivo.

## Como um documento é julgado

`artifact_provenance.domain.formats` responde por formato e versão:

- `readable`: está em `reads`;
- `newer`: mesma versão principal, feito por um sistema mais novo. Pode ser mostrado com aviso;
  nada é gravado a partir dele;
- `refused`: outra versão principal, versão inválida ou formato fora da lista.

As telas, a revisão e a pasta de saída usam esse julgamento por
`artifact_provenance.adapters.formats` (ADR-088, D7 a D9).

## Ao mudar um formato

1. Mude o schema e a constante do código.
2. Mude `writer.version` e acrescente a versão nova em `reads`, sem tirar a anterior.
3. Se o leitor aceita mais de uma versão, declare as versões numa constante em `readers`.

Um schema novo com `schema_version` precisa entrar em `formats` ou em `others`. Ao fechar uma
sprint, acrescente a entrada dela em `releases`. O teste
`tests/backend/artifact_provenance/formats/test_format_registry.py` confere tudo isso contra o código e os schemas.

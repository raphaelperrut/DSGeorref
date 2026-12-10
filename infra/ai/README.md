# Registro oficial de casadores (BC-009, EPIC-050)

- `matcher-registry.json`: os casadores que a instância conhece e os ModelPacks que cada
  casador de IA pode usar. Contrato e regras:
  `contracts/contexts/ai_recovery/ai/registro-de-casadores/`.

Hoje o registro tem o casador `classico`, que não usa modelo, e o `disk-lightglue`
(capability `ia-lightglue@1.0.0` do catálogo do ProcessingPlan), ainda sem pack pinado.
O pack DISK + LightGlue em ONNX é pinado no Lote 2.

Pinar um pack é publicar uma versão nova deste registro, com o id, a versão e o digest
(`sha256`) do manifesto. Os pesos nunca entram no repositório: são baixados uma vez, à mão,
e conferidos com:

```bash
dsgeorref ops modelpack-verify MANIFESTO.json --dir PASTA-DO-PACK \
  --registry infra/ai/matcher-registry.json
```

Para retirar um pack sem apagar o histórico, mude o status dele para `disabled`.

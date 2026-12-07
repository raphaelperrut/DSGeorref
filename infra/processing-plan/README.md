# Catálogos oficiais do ProcessingPlan (EPIC-029)

- `stage-catalog.json`: as etapas canônicas, em ordem.
- `capability-catalog.json`: as capabilities de cada etapa.

Contrato e invariantes: `contracts/contexts/processing_plan/geo/etapas-e-capabilities/`.
Mudar uma etapa ou capability é publicar uma versão nova do catálogo; o teste
`tests/backend/processing_plan/catalog/` confere os dois arquivos contra o schema e o
domínio.

- `planning-profile.json`: o perfil de planejamento da instância, usado pela API-004 para
  criar planos. Define as etapas, a evidência garantida para cada imagem e o orçamento.
  Contrato: `contracts/contexts/processing_plan/geo/api-de-planos/`.

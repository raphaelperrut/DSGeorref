# Nomes geográficos do IBGE (BNGB)

`ops relative-mosaic-names` pergunta ao Banco de Nomes Geográficos do Brasil, um por um, pelos nomes
lidos nas fotos que nem o ajuste nem os números posicionaram (EPIC-099, ADR-076 D5). Só o nome sai
do computador: nem a foto, nem o lugar.

- Serviço: `https://servicodados.ibge.gov.br/api/v1/bngb/padrao/{nome}/nomesgeograficos`.
- Nada do banco fica no repositório: só o ponto de referência dos nomes que casaram vai para o
  documento do lote. Crédito: IBGE, Banco de Nomes Geográficos do Brasil.
- **Licença:** a página da API não traz termos de uso. Confirmar com o IBGE antes de redistribuir.
- O banco tem hidrografia, relevo, limites e localidades. Fazendas e estações antigas, em geral, não.

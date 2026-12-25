# Leitura do que está escrito nas fotos

EPIC-099 Lote 4 (BC-009, ADR-076 D5). `ops relative-mosaic-read MOSAICO --adjusted --modelpack --pack-dir --registry --out` lê as fotos que o ajuste do mosaico não posicionou, e só quando há alguma: elas inteiras, os cantos das outras (o número próprio) e, inteiras, as que têm o número citado numa das que faltam.

- Grava um `photo-notes` 1.0.0 por foto (`photo-notes.schema.json`). Uma foto já lida, com o mesmo SHA-256 e o mesmo pack, não é lida de novo.
- O leitor é o ModelPack `pp-ocrv3-onnx`, opcional como os casadores de IA (`infra/ai/README.md`).
- Quem interpreta as leituras é o `ops relative-mosaic-notes` (BC-008) e o `ops relative-mosaic-names` (BC-005).
- As leituras são do acervo do operador: não entram no repositório.

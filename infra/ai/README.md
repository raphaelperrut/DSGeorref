# Registro oficial de casadores e ModelPacks (BC-009, EPIC-050)

- `matcher-registry.json` (1.3.0): os casadores que a instância conhece e os ModelPacks que
  cada casador de IA pode usar. Contrato e regras:
  `contracts/contexts/ai_recovery/ai/registro-de-casadores/`.
- `model-packs/disk-lightglue-onnx-1.0.0.json`: o manifesto do pack DISK + LightGlue, pinado
  no registro como `promoted` desde o benchmark do EPIC-050 Lote 4 no AST-10
  (`infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-050-cascata.json`). Para voltar
  atrás, o pin passa a `disabled` (fica registrado e nunca roda) e o casador clássico
  segue intacto.
- `model-packs/loftr-outdoor-onnx-1.0.0.json`: o manifesto do pack LoFTR (semi-denso,
  ADR-074), `promoted` pelo benchmark do EPIC-112 Lote 3
  (`infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-112-loftr.json`).

| Casador | Capability | Pack pinado | Status |
|---|---|---|---|
| `classico` | `classico@1.0.0` | nenhum (não usa modelo) | — |
| `disk-lightglue` | `ia-lightglue@1.0.0` | `disk-lightglue-onnx` 1.0.0 | `promoted` |
| `loftr` | `ia-loftr@1.0.0` | `loftr-outdoor-onnx` 1.0.0 | `promoted` |

## Instalar a IA (opcional)

A IA é uma instalação à parte: sem ela, tudo funciona com o casador clássico.

1. ONNX Runtime, na versão em que o pack foi conferido (o manifesto exige no mínimo a
   1.16.0):

   ```bash
   uv pip install --python .venv onnxruntime==1.32.0
   ```

   Ele traz só `flatbuffers` e `protobuf`. Licenças: onnxruntime MIT, flatbuffers
   Apache-2.0, protobuf BSD-3-Clause. Ele não entra no `uv.lock`, como o Tesseract do
   EPIC-048: o CI testa a IA com um runner de mentira, e o teste real roda onde o ONNX
   Runtime e os pesos estiverem.

   **Na placa de vídeo NVIDIA (EPIC-101).** Troque o pacote pelo `onnxruntime-gpu`, que traz as
   bibliotecas do CUDA junto (uns 2 GB; o CUDA Toolkit não é preciso). Os dois pacotes não
   convivem: desinstale um antes de instalar o outro.

   ```bash
   uv pip uninstall --python .venv onnxruntime
   uv pip install --python .venv "onnxruntime-gpu[cuda,cudnn]==1.26.0" nvidia-cudnn-cu12==9.10.2.21
   ```

   O cuDNN fica na 9.10: a 9.29 tem uma biblioteca a mais, que o ONNX Runtime 1.26 não carrega,
   e falha na primeira convolução. A 1.26.0 é a última com CUDA 12, para drivers da NVIDIA a partir do 528. Da 1.27.0 em
   diante o CUDA é o 13, que pede driver 580 ou mais novo. `DSGEOREF_AI_DEVICE=cuda` liga a
   placa (nos roteiros, `-Cuda`); sem isso, tudo segue no processador, mesmo com esse pacote.
   Uma placa pedida que não responde é erro, nunca uma volta calada ao processador, e a versão
   gravada nos relatórios diz onde rodou (`1.26.0+cuda`). As bibliotecas do CUDA e do cuDNN
   têm licença própria da NVIDIA: servem para uso na máquina e não são redistribuídas aqui.

2. Os pesos, à mão, uma vez, numa pasta fora do repositório (por exemplo
   `C:\Users\<você>\Documents\modelpacks\disk-lightglue-onnx-1.0.0`). São os dois arquivos
   do LightGlue-ONNX v1.0.0 (Apache-2.0):
   - `https://github.com/fabio-sim/LightGlue-ONNX/releases/download/v1.0.0/disk.onnx`
     (4,4 MB);
   - `https://github.com/fabio-sim/LightGlue-ONNX/releases/download/v1.0.0/disk_lightglue_fused_cpu.onnx`
     (45,8 MB).

   Os pesos nunca entram no repositório, e nada é baixado em execução.

3. Conferir e provar:

   ```bash
   dsgeorref ops modelpack-verify infra/ai/model-packs/disk-lightglue-onnx-1.0.0.json \
     --dir PASTA-DO-PACK --registry infra/ai/matcher-registry.json
   dsgeorref ops modelpack-probe infra/ai/model-packs/disk-lightglue-onnx-1.0.0.json \
     --dir PASTA-DO-PACK --registry infra/ai/matcher-registry.json
   ```

   O `modelpack-verify` confere licença, pin, status e o SHA-256 de cada arquivo. O
   `modelpack-probe` faz isso e ainda monta o runner e casa duas vezes uma cena sintética
   com deformação conhecida: passa quando as duas execuções dão os mesmos pares, com pelo
   menos 50 pares e os cantos a até 2 px. O teste real do pack roda com
   `DSGEOREF_MODELPACK_DIR=PASTA-DO-PACK`.

## O pack do LoFTR

Os três arquivos ONNX (63 MB) não são publicados por ninguém: saem dos pesos dos autores,
uma vez, num ambiente à parte, que o produto nunca usa.

1. Baixar `loftr_outdoor.ckpt` (46 MB, Apache-2.0) de
   `https://huggingface.co/kornia/loftr/resolve/main/loftr_outdoor.ckpt`.
2. Converter, para uma pasta fora do repositório:

   ```bash
   python tools/modelpacks/export_loftr_onnx.py loftr_outdoor.ckpt PASTA-DO-PACK
   ```

   A ferramenta confere o SHA-256 do checkpoint e mostra o de cada arquivo gerado. Os do
   manifesto foram feitos com Python 3.13, torch 2.16.0, kornia 0.9.2 e onnx 1.24.0; com
   outras versões os bytes podem mudar, e o `modelpack-verify` recusa os arquivos.
3. Conferir e provar com `modelpack-verify` e `modelpack-probe`, como acima, com
   `infra/ai/model-packs/loftr-outdoor-onnx-1.0.0.json`. O teste real roda com
   `DSGEOREF_LOFTR_DIR=PASTA-DO-PACK`.

A foto precisa caber em 832 px na resolução de trabalho: 20 m/px é o que o experimento usou.

## O leitor de texto (EPIC-099, ADR-076 D5)

`model-packs/pp-ocrv3-onnx-1.0.0.json` lê os números e os nomes escritos nas fotos, e só serve para
sugerir onde procurar as que faltam. Tem registro próprio, `text-reader-registry.json`, e fica
`provisional`. São dois modelos do PP-OCRv3 (PaddleOCR, Apache-2.0; 13 MB), como distribuídos em ONNX
no pacote `rapidocr-onnxruntime` 1.2.3 do PyPI. Só os modelos são usados, não o pacote.

```bash
python tools/modelpacks/fetch_text_reader.py --out PASTA-DO-PACK
```

A ferramenta confere o tamanho e o SHA-256 de cada arquivo antes de gravar. O teste real roda com
`DSGEOREF_TEXT_READER_DIR=PASTA-DO-PACK`. Nos roteiros de lote: `-PackTexto PASTA-DO-PACK`.

## Usar a IA num corpus

`ops georef-escalate` roda a IA só nos pares em que o clássico falhou ou o SGV rejeitou.
Os comandos e as regras ficam em
`contracts/contexts/ai_recovery/ai/registro-de-casadores/README.md`. Para a IA, um perfil
de casamento com GSD de trabalho de 8 m é o que o spike #1127 usou.

## Pinar, promover ou retirar um pack

Publicar uma versão nova de `matcher-registry.json` com o id, a versão e o digest
(`sha256`) do manifesto. Para retirar um pack sem apagar o histórico, mude o status dele
para `disabled`; ele fica registrado e nunca mais roda.

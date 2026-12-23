# Lotes operacionais

Fotos para entregar, sem gabarito: manifesto de corpus 1.2.0 com `purpose: operational`,
montado pelo `ops lot-manifest`. O roteiro `lote-operacional.ps1` roda a cadeia inteira pelo
sistema (IA, SGV oficial, câmera e MDT do projeto, render, pontos, proveniência, resultados
do lote).

- **Rodada 1:** só as fotos que o operador posiciona (`-Dica "FOTO=LON,LAT"`).
- **`-GsdTrabalho`:** pixel de trabalho do casamento para referências mais grossas (TM: 30).
- **`lote-cascata.ps1`:** a cascata inteira (CBERS, depois TM, SPOT com ponte e MSS pelas pastas do operador), com câmera e ortofoto em cada rodada.
- **`-PackLoftr`:** pasta do ModelPack do LoFTR (EPIC-112). Em cada rodada, ele tenta de novo só
  os pares que o LightGlue não resolveu, e o resultado sai em `rodada-N-loftr`.
- **Conferência entre vizinhas** (na cascata, `ops neighbour-check`): compara as fotos entregues onde se sobrepõem, sem gabarito. A que não encaixa troca de tentativa ou volta às fontes que ainda não tentou, mesmo aceita. `vizinhas-N.json` guarda cada conferência, e o roteiro avisa no fim quais fotos continuam fora.
- **`entrega\final`** (na cascata): por foto, só os arquivos da tentativa que vale na última conferência. O `tentativas.txt` liga o número de cada tentativa da `cascata.json` à pasta dela.
- **Rodada 2:** todas, posicionadas pelo mosaico relativo (EPIC-098) a partir de uma foto
  estimada na rodada 1 (`-Ancora`, `-AncoraRodada`, `-Mosaico`).

Nada é avaliado contra gabarito; quem decide é o SGV de cada foto.

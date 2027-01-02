import type { Key } from "../../contracts/frontend-shell/screens";

/** What the guide says, in the two languages. A text of a screen is quoted from the screen itself. */
export const TOPICS = ["comecar", "lote", "decisao", "revisao", "ia", "problemas", "arquivos"] as const;
export type Topic = (typeof TOPICS)[number];
export const PHOTO_REASONS = ["why.without_place", "why.not_tried", "why.rejected", "why.reviewable", "why.does_not_fit", "why.refused"] as const satisfies readonly Key[];
export const LOT_REASONS = ["failure.place_not_found", "failure.imagery_unavailable", "failure.does_not_fit", "failure.graphics_card", "failure.missing_file", "failure.inpe_email_missing", "failure.few_photos"] as const satisfies readonly Key[];
/** Every reason the screens can give; one more there without an advice here does not compile. */
type Told = Extract<Key, `failure.${string}` | `why.${string}`>;
export type Advice = Record<Exclude<Told, "why.unknown">, string>;

export type Figure = "strip" | "scale" | "stages" | "spread" | "fits" | "practice" | "photo-reasons" | "lot-reasons";
export type Block = string | { list: readonly string[] } | { rows: readonly (readonly [string, string])[] } | { figure: Figure; caption?: string };
export type Section = { title?: string; body: readonly Block[] };
type Text = { title: string; sections: readonly Section[] };
export type Case = { doubt: Extract<Key, `doubt.${string}`>; good: boolean; why: string };
export type Content = {
  topics: Record<Topic, Text>; advice: Advice;
  /** The example lot: made-up photos, in the order they are asked. */
  cases: readonly Case[];
};

const pt: Content = {
  topics: {
    comecar: { title: "Antes de começar", sections: [
      { body: [
        "O sistema recebe uma pasta de fotografias aéreas digitalizadas, sem coordenadas, e devolve imagens georreferenciadas. Você não precisa dizer onde elas caem.",
        { list: [
          "Uma pasta com as fotos em .tif, num disco que o servidor enxerga. Os seus arquivos não são alterados.",
          "Fotos do mesmo voo, que se sobrepõem. O sistema encaixa uma na outra antes de procurar o lugar.",
          "A resolução das fotos no terreno, em metros, e a década.",
          "O seu e-mail cadastrado no INPE, salvo em Minha conta. Com ele o sistema baixa as imagens do CBERS.",
        ] }] },
      { title: "Quantas fotos pôr num lote", body: [
        "Quanto mais fotos vizinhas, maior o mosaico e mais fácil achar o lugar no Brasil. Num teste com fotos do mesmo voo, 7 não bastaram, e 14 foram achadas em 20 minutos.",
        { figure: "strip", caption: "Fotos vizinhas se sobrepõem, na mesma faixa e entre faixas. Sem essa área em comum, elas não se encaixam." }] },
      { title: "Como saber a resolução", body: [
        "É o tamanho de um pixel no terreno. Multiplique o denominador da escala da foto por 0,0254 e divida pela resolução do escâner, em dpi. Uma foto 1:60.000 digitalizada a 600 dpi tem 2,54 m.",
        { figure: "scale", caption: "Resolução no terreno, em metros, por escala da foto e resolução do escâner." }] },
    ] },
    lote: { title: "Fazer um lote", sections: [
      { body: [{ list: [
        "Crie um projeto. Ele junta os lotes do mesmo voo ou da mesma região e guarda a resolução e a década.",
        "Em Novo lote, escolha a pasta. O sistema diz quantas fotos achou e se o lote cabe no disco.",
        "Se souber a região, escreva o município ou a folha: a busca começa por lá. Se não souber, deixe como está.",
        "Inicie o lote. Um lote é processado por vez, por ordem de chegada. Pode fechar o navegador.",
        "No fim, veja o resultado, revise as fotos em dúvida e baixe os arquivos.",
      ] }] },
      { title: "O que acontece em cada etapa", body: [{ figure: "stages" }] },
      { title: "Cancelar, continuar e desligar", body: [
        "Cancelar para o processamento em segundos, e os arquivos prontos ficam. Continuar segue do que já estava feito. Se o servidor for desligado no meio, o lote volta sozinho quando ele ligar."] },
    ] },
    decisao: { title: "Como o sistema decide", sections: [
      { body: [
        "A IA e os outros métodos só propõem pontos em comum entre a foto e a imagem de satélite. Quem decide se a foto está no lugar certo é um verificador de regras geométricas, que não usa IA. O nome técnico dele é SGV, e aparece nos relatórios.",
        "O verificador olha quantos pontos concordam, se estão espalhados pela foto, qual é o erro e se a foto ficou torta.",
        { figure: "spread", caption: "Pontos espalhados seguram a foto inteira. Pontos num canto só deixam o resto solto." }] },
      { title: "As três respostas", body: [{ rows: [
        ["Pronta", "Passou em todas as regras."],
        ["Revisar", "Nenhuma regra eliminatória falhou, mas alguma medida ficou no meio do caminho. Uma pessoa decide."],
        ["Não georreferenciada", "Não há posição confiável. A foto continua na entrega, com o motivo e o arquivo original."],
      ] }] },
      { title: "O que quer dizer a precisão", body: [
        "A precisão estimada é a distância mediana entre pontos da foto e da imagem de satélite. Metade dos pontos está mais perto do que ela, e metade, mais longe.",
        "Ela não foi medida no terreno. Serve para comparar e escolher fotos, não para enquadrar um produto numa norma. A imagem de satélite também tem o erro dela.",
        "Relevo corrigido (ortofoto) quer dizer que o sistema calculou a câmera e tirou o deslocamento causado por morros e vales. Em terreno com menos de 150 m de desnível, a foto pode sair sem essa correção."] },
    ] },
    revisao: { title: "Revisar as fotos", sections: [
      { body: [
        "Na revisão, a foto aparece sobre a imagem de satélite do mesmo lugar. Arraste o controle de um lado para o outro e compare o que não muda com o tempo.",
        { figure: "fits", caption: "À esquerda, o rio e a estrada continuam de uma imagem para a outra. À direita, eles se quebram na borda da foto. Desenhos feitos para este guia." }] },
      { title: "O que olhar", body: [{ list: [
        "Curvas de rio, encontros de estrada, linhas de trem e divisas antigas.",
        "Os quatro cantos, não só o meio.",
        "O formato da foto. Ela deve parecer um quadrado, sem um lado muito maior que o outro.",
      ] }] },
      { title: "O que pode enganar", body: [{ list: [
        "Cidade que cresceu, mata que virou lavoura e represa nova mudam a paisagem, não a posição. Se o rio e a estrada antiga batem, a foto está certa.",
        "Lavouras parecidas, lado a lado, podem parecer encaixadas num lugar errado. Procure algo que só exista ali.",
      ] }] },
      { title: "Na dúvida, recuse", body: [
        "A foto recusada sai das georreferenciadas, mas não é apagada, e dá para mudar de ideia depois. Uma foto no lugar errado engana quem a usar.",
        { figure: "practice" }] },
    ] },
    ia: { title: "O papel da IA", sections: [
      { body: [
        "A IA procura pontos iguais em duas imagens de épocas diferentes. Ela não cria, não retoca e não muda nada na foto, e não decide se a foto é aceita.",
        { rows: [
          ["DISK + LightGlue", "É a primeira a tentar. Procura cantos e marcas bem definidas. Pacote disk-lightglue-onnx 1.0.0."],
          ["LoFTR", "Entra nas fotos que a primeira não resolveu. Compara a imagem inteira, o que ajuda quando a paisagem mudou muito. Pacote loftr-outdoor-onnx 1.0.0."],
        ] }] },
      { title: "Quando ela é usada", body: [
        "Na busca do lugar e no casamento com as imagens de satélite. Entre fotos vizinhas, do mesmo voo, o sistema usa um método sem IA, que basta porque elas são parecidas.",
        "Em cada foto do resultado, Como foi feito diz se a IA casou a foto, e Ver detalhes diz qual delas."] },
      { title: "Quanto custa", body: [
        "Não custa dinheiro: as duas são abertas e rodam no próprio servidor, e as fotos não saem dele. Custa tempo de máquina. Com placa de vídeo, a busca no Brasil inteiro leva de 20 a 45 minutos; sem ela, umas 5 horas."] },
      { title: "O que ela não faz bem", body: [{ list: [
        "Área que mudou por completo desde a foto.",
        "Mata fechada ou água, sem nada que marque o lugar.",
        "Lotes pequenos, com poucas fotos vizinhas.",
      ] }, "Você não escolhe a IA nem regula nada. O que está nas suas mãos é a pasta de fotos, a região, a revisão das fotos em dúvida, e cancelar o lote."] },
    ] },
    problemas: { title: "Quando algo não dá certo", sections: [
      { title: "Uma foto não foi georreferenciada", body: [{ figure: "photo-reasons" }] },
      { title: "O lote parou", body: ["O motivo aparece na página do lote. Resolva e use Continuar: o que já estava pronto é aproveitado. Se o motivo não estiver nesta lista, copie o texto e mostre ao administrador.", { figure: "lot-reasons" }] },
    ] },
    arquivos: { title: "Os arquivos de saída", sections: [
      { body: [
        "Tudo fica na pasta entrega, dentro da pasta do lote no servidor. Em Baixar lote você copia o endereço dela ou baixa os arquivos.",
        { rows: [
          ["georreferenciadas", "As imagens em GeoTIFF, em SIRGAS 2000 (EPSG:4674), com a máscara da área válida de cada uma, e a etiqueta em PDF para colar na caixa das fotos."],
          ["recusadas", "As que uma pessoa recusou na revisão."],
          ["sem-georreferencia", "O motivo de cada foto que não deu e o que foi tentado."],
          ["fotos.csv", "Todas as fotos do lote, com o endereço da original e da georreferenciada. Abre no Excel."],
          ["contorno.geojson", "O contorno de todas as fotos juntas. Abre no QGIS."],
          ["pontos", "Os pontos usados e os descartados de cada foto, para conferir no QGIS."],
          ["relatorios", "O que foi medido e decidido em cada foto, e de onde ela veio: a cena, a IA e os perfis, com SHA-256. O resumo está em Ver detalhes, no quadro Origem."],
          ["historico", "Só depois de uma revisão: a lista dos arquivos de cada entrega anterior, com a impressão digital (SHA-256) de cada um."],
          ["LEIA-ME.txt e resultados.html", "O resumo do lote, com as limitações, as licenças e os créditos."],
          ["mapa-de-calor.html", "O mesmo do botão Mapa de calor: onde cada foto encaixou pior, em metros, e onde foi esticada, em %. Serve para conferir e não muda o resultado. Abre sem internet."],
        ] }] },
      { title: "Antes de distribuir", body: [
        "Leia as licenças no LEIA-ME. As ortofotos levam a licença do modelo do terreno usado, e a do FathomDEM não permite uso comercial."] },
      { title: "Achar um lote antigo", body: [
        "No Histórico, procure pela folha 1:100.000 (MI ou INOM), pelo nome de uma foto, do projeto ou do lote, ou por uma data: a do fim do lote ou a da foto. Uma folha mostra todo lote que toca nela, mesmo que a maior parte dele esteja em outra.",
        "Baixar lista leva os lotes que estão na tela, com a situação e o lugar de cada foto: em planilha, para o Excel, ou em GeoPackage, para o QGIS.",
        "Para baixar vários lotes de uma vez, marque cada um e use Baixar marcados. Dá para levar uma de cada foto, a melhor, ou todas, separadas por lote. Quando a mesma foto está em mais de um lote, vale primeiro a aceita pelo sistema, depois a aprovada por uma pessoa e por fim a que espera revisão. Entre iguais, vale a de menor erro; com até 1 m de diferença, a mais recente. Nada é apagado.",
        "Lotes antigos continuam abrindo depois de uma atualização. Um lote feito por uma versão mais nova abre só para ver, com um aviso.",
        "O sistema guarda no banco o que cada lote entregou: as contagens, as folhas, a situação e o lugar de cada foto. Se a pasta de saída for movida ou apagada, isso continua no Histórico. As imagens e os arquivos ficam só na pasta: faça uma cópia antes de apagar.",
        "Se você mudou a pasta de lugar, use Informar a nova pasta e escolha a pasta inteira do lote, a que tem a entrega dentro. O sistema confere se ela é mesmo desse lote e se nenhum arquivo falta ou mudou. Depois disso, a revisão e o download voltam. Apagar o lote não apaga os arquivos de uma pasta que você mudou de lugar."] },
    ] },
  },
  advice: {
    "why.without_place": "Ela não encaixou em nenhuma outra do lote, ou o grupo dela é pequeno. Faça um lote novo com ela e mais fotos vizinhas do mesmo voo.",
    "why.not_tried": "Pode ter faltado imagem de satélite daquela área. Num lote novo, com as vizinhas dela, o sistema tenta outra vez.",
    "why.rejected": "Faça um lote novo com ela e mais fotos vizinhas, que podem servir de apoio. Se não der, ela fica para georreferenciar à mão em outro programa.",
    "why.reviewable": "Mais fotos vizinhas num lote novo costumam ajudar. O que foi tentado está na pasta sem-georreferencia.",
    "why.does_not_fit": "Compare com as vizinhas antes de usar qualquer posição dela. Os relatórios trazem a diferença em metros.",
    "why.refused": "Se foi engano, quem pode modificar o projeto abre a revisão de novo e aprova.",
    "failure.place_not_found": "Se você souber a região, escreva o município ou a folha no lote novo.",
    "failure.imagery_unavailable": "O INPE libera 10 downloads por hora para cada e-mail. Espere uma hora e use Continuar. Se repetir, confira o e-mail em Minha conta e a internet do servidor.",
    "failure.does_not_fit": "Libere espaço no disco da pasta de saída, ou divida as fotos em lotes menores.",
    "failure.graphics_card": "Feche outros programas que usam a placa no servidor e use Continuar. Se repetir, fale com o administrador.",
    "failure.missing_file": "O administrador vê ali qual pasta não foi encontrada. Um disco externo desligado é a causa mais comum.",
    "failure.inpe_email_missing": "Quem criou o lote salva o e-mail em Minha conta e depois usa Continuar.",
    "failure.few_photos": "Escolha uma pasta com mais fotos vizinhas. Só contam arquivos .tif.",
  },
  cases: [
    { doubt: "doubt.few_points", good: true, why: "O rio e a estrada passam da foto para o satélite sem quebrar, nos quatro lados." },
    { doubt: "doubt.loose", good: false, why: "O rio e a estrada se quebram na borda, todos para o mesmo lado. A foto está deslocada." },
    { doubt: "doubt.bent", good: false, why: "A esquerda encaixa, mas a direita não, e a foto não parece um quadrado. Ela está torta." },
    { doubt: "doubt.few_points", good: true, why: "As lavouras são novas e não havia cidade, mas o rio e a estrada antiga batem. A paisagem mudou, a posição não." },
  ],
};

const en: Content = {
  topics: {
    comecar: { title: "Before you start", sections: [
      { body: [
        "The system takes a folder of scanned aerial photos, without coordinates, and gives back georeferenced images. You do not need to say where they are.",
        { list: [
          "A folder with the photos in .tif, on a disk the server can see. Your files are not changed.",
          "Photos of the same flight, which overlap. The system fits one to the other before it looks for the place.",
          "The resolution of the photos on the ground, in metres, and the decade.",
          "Your e-mail registered with INPE, saved in My account. The system downloads the CBERS images with it.",
        ] }] },
      { title: "How many photos in a lot", body: [
        "The more neighbouring photos, the larger the mosaic and the easier it is to find the place in Brazil. In a test with photos of one flight, 7 were not enough, and 14 were found in 20 minutes.",
        { figure: "strip", caption: "Neighbouring photos overlap, along a strip and between strips. Without this common area, they do not fit together." }] },
      { title: "How to know the resolution", body: [
        "It is the size of a pixel on the ground. Multiply the denominator of the photo scale by 0.0254 and divide by the resolution of the scanner, in dpi. A 1:60,000 photo scanned at 600 dpi has 2.54 m.",
        { figure: "scale", caption: "Resolution on the ground, in metres, by photo scale and scanner resolution." }] },
    ] },
    lote: { title: "Make a lot", sections: [
      { body: [{ list: [
        "Create a project. It holds the lots of one flight or region, and keeps the resolution and the decade.",
        "In New lot, choose the folder. The system says how many photos it found and whether the lot fits in the disk.",
        "If you know the region, write the municipality or the sheet: the search begins there. If not, leave it as it is.",
        "Start the lot. One lot runs at a time, in order of arrival. You can close the browser.",
        "At the end, see the result, review the photos in doubt and download the files.",
      ] }] },
      { title: "What happens in each stage", body: [{ figure: "stages" }] },
      { title: "Cancel, continue and turn off", body: [
        "Cancel stops the processing within seconds, and the files already made stay. Continue goes on from what was done. If the server is turned off in the middle, the lot comes back by itself when it is on again."] },
    ] },
    decisao: { title: "How the system decides", sections: [
      { body: [
        "The AI and the other methods only propose points in common between the photo and the satellite image. What decides whether the photo is in the right place is a verifier of geometric rules, which uses no AI. Its technical name is SGV, and it appears in the reports.",
        "The verifier looks at how many points agree, whether they are spread over the photo, how large the error is and whether the photo came out bent.",
        { figure: "spread", caption: "Points spread out hold the whole photo. Points in one corner leave the rest loose." }] },
      { title: "The three answers", body: [{ rows: [
        ["Ready", "It passed every rule."],
        ["Review", "No eliminating rule failed, but some measure was halfway. A person decides."],
        ["Not georeferenced", "There is no reliable position. The photo stays in the delivery, with the reason and the original file."],
      ] }] },
      { title: "What the accuracy means", body: [
        "The estimated accuracy is the median distance between points of the photo and of the satellite image. Half of the points are closer than it, and half are farther.",
        "It was not measured on the ground. It serves to compare and choose photos, not to place a product in a standard. The satellite image has its own error too.",
        "Corrected relief (orthophoto) means that the system calculated the camera and removed the displacement caused by hills and valleys. Where the ground varies less than 150 m, the photo may come without this correction."] },
    ] },
    revisao: { title: "Review the photos", sections: [
      { body: [
        "In the review, the photo is shown over the satellite image of the same place. Drag the control from one side to the other and compare what does not change with time.",
        { figure: "fits", caption: "On the left, the river and the road go on from one image to the other. On the right, they break at the edge of the photo. Drawings made for this guide." }] },
      { title: "What to look at", body: [{ list: [
        "Bends of rivers, road junctions, railways and old boundaries.",
        "The four corners, not only the middle.",
        "The shape of the photo. It should look like a square, without one side much longer than the other.",
      ] }] },
      { title: "What can mislead", body: [{ list: [
        "A town that grew, a forest that became farmland and a new reservoir change the landscape, not the position. If the river and the old road match, the photo is right.",
        "Similar fields side by side may seem to fit in a wrong place. Look for something that exists only there.",
      ] }] },
      { title: "In doubt, refuse", body: [
        "A refused photo leaves the georeferenced ones, but is not deleted, and you can change your mind later. A photo in the wrong place misleads whoever uses it.",
        { figure: "practice" }] },
    ] },
    ia: { title: "What the AI does", sections: [
      { body: [
        "The AI looks for the same points in two images of different times. It does not create, retouch or change anything in the photo, and does not decide whether the photo is accepted.",
        { rows: [
          ["DISK + LightGlue", "The first to try. It looks for corners and well-defined marks. Pack disk-lightglue-onnx 1.0.0."],
          ["LoFTR", "It takes the photos the first one did not solve. It compares the whole image, which helps when the landscape changed a lot. Pack loftr-outdoor-onnx 1.0.0."],
        ] }] },
      { title: "When it is used", body: [
        "In the search for the place and in the matching with the satellite images. Between neighbouring photos, of the same flight, the system uses a method without AI, which is enough because they are alike.",
        "In each photo of the result, How it was made says whether the AI matched the photo, and See details says which one."] },
      { title: "What it costs", body: [
        "It costs no money: both are open and run on the server itself, and the photos do not leave it. It costs machine time. With a graphics card, the search of the whole of Brazil takes 20 to 45 minutes; without it, about 5 hours."] },
      { title: "What it does not do well", body: [{ list: [
        "An area that changed completely since the photo.",
        "Closed forest or water, with nothing to mark the place.",
        "Small lots, with few neighbouring photos.",
      ] }, "You do not choose the AI or tune anything. What is in your hands is the folder of photos, the region, the review of the photos in doubt, and cancelling the lot."] },
    ] },
    problemas: { title: "When something goes wrong", sections: [
      { title: "A photo was not georeferenced", body: [{ figure: "photo-reasons" }] },
      { title: "The lot stopped", body: ["The reason is on the page of the lot. Solve it and use Continue: what was already done is used. If the reason is not in this list, copy the text and show it to the administrator.", { figure: "lot-reasons" }] },
    ] },
    arquivos: { title: "The output files", sections: [
      { body: [
        "Everything is in the folder entrega, inside the folder of the lot on the server. In Download lot you copy its address or download the files.",
        { rows: [
          ["georreferenciadas", "The images in GeoTIFF, in SIRGAS 2000 (EPSG:4674), with the mask of the valid area of each, and the PDF label for the box of the photos."],
          ["recusadas", "The ones a person refused in the review."],
          ["sem-georreferencia", "The reason of each photo that did not work and what was tried."],
          ["fotos.csv", "Every photo of the lot, with the address of the original and of the georeferenced one. Opens in Excel."],
          ["contorno.geojson", "The outline of all the photos together. Opens in QGIS."],
          ["pontos", "The points used and discarded in each photo, to check in QGIS."],
          ["relatorios", "What was measured and decided in each photo, and where it came from: the scene, the AI and the profiles, with SHA-256. The summary is in See details, under Origin."],
          ["historico", "Only after a review: the list of the files of each earlier delivery, with the fingerprint (SHA-256) of each."],
          ["LEIA-ME.txt and resultados.html", "The summary of the lot, with the limitations, the licences and the credits."],
          ["mapa-de-calor.html", "The same as the Heat map button: where each photo fits worse, in metres, and where it was stretched, in %. It is for checking and does not change the result. It opens without the internet."],
        ] }] },
      { title: "Before you distribute", body: [
        "Read the licences in LEIA-ME. The orthophotos carry the licence of the terrain model used, and the one of FathomDEM does not allow commercial use."] },
      { title: "Find an old lot", body: [
        "In the History, search by the 1:100,000 sheet (MI or INOM), by the name of a photo, of the project or of the lot, or by a date: the one the lot ended or the one of the photo. A sheet shows every lot that touches it, even when most of it is in another.",
        "Download list takes the lots on the screen, with how each photo ended and where it is: as a spreadsheet, for Excel, or as a GeoPackage, for QGIS.",
        "To download several lots at once, mark them and use Download marked. You can take one of each photo, the best, or all of them, separated by lot. When the same photo is in more than one lot, accepted ones come first, then those a person approved, then those still for review. Among equals, the smallest error counts, and up to 1 m of difference, the most recent. Nothing is deleted.",
        "Old lots still open after an update. A lot made by a newer version opens only to be seen, with a notice.",
        "The system keeps in the database what each lot delivered: the counts, the sheets, and how each photo ended and where it is. If the output folder is moved or deleted, that stays in the History. The images and the files are only in the folder: make a copy before deleting it.",
        "If you moved the folder, use Say where the folder is and choose the whole folder of the lot, the one with entrega inside. The system checks that it is really of that lot and that no file is missing or changed. After that, the review and the download are back. Deleting the lot does not delete the files of a folder you moved."] },
    ] },
  },
  advice: {
    "why.without_place": "It did not fit any other photo of the lot, or its group is small. Make a new lot with it and more neighbouring photos of the same flight.",
    "why.not_tried": "A satellite image of that area may have been missing. In a new lot, with its neighbours, the system tries again.",
    "why.rejected": "Make a new lot with it and more neighbouring photos, which can support it. If that fails, it is left to be georeferenced by hand in another program.",
    "why.reviewable": "More neighbouring photos in a new lot usually help. What was tried is in the folder sem-georreferencia.",
    "why.does_not_fit": "Compare it with its neighbours before using any position of it. The reports have the difference in metres.",
    "why.refused": "If it was a mistake, who can change the project opens the review again and approves it.",
    "failure.place_not_found": "If you know the region, write the municipality or the sheet in the new lot.",
    "failure.imagery_unavailable": "INPE allows 10 downloads per hour for each e-mail. Wait an hour and use Continue. If it happens again, check the e-mail in My account and the internet of the server.",
    "failure.does_not_fit": "Free some space on the disk of the output folder, or split the photos in smaller lots.",
    "failure.graphics_card": "Close other programs that use the card on the server and use Continue. If it happens again, talk to the administrator.",
    "failure.missing_file": "The administrator sees there which folder was not found. An external disk that is off is the most common cause.",
    "failure.inpe_email_missing": "Whoever created the lot saves the e-mail in My account and then uses Continue.",
    "failure.few_photos": "Choose a folder with more neighbouring photos. Only .tif files count.",
  },
  cases: [
    { doubt: "doubt.few_points", good: true, why: "The river and the road go from the photo to the satellite image without a break, on the four sides." },
    { doubt: "doubt.loose", good: false, why: "The river and the road break at the edge, all to the same side. The photo is displaced." },
    { doubt: "doubt.bent", good: false, why: "The left fits, but the right does not, and the photo does not look like a square. It is bent." },
    { doubt: "doubt.few_points", good: true, why: "The fields are new and there was no town, but the river and the old road match. The landscape changed, the position did not." },
  ],
};

export const guides: Record<"pt-BR" | "en", Content> = { "pt-BR": pt, en };

# Servidor do DSGeorref (EPIC-113, ADR-079)

O servidor fica num computador da rede, e as pessoas abrem as telas pelo navegador.

## Antes

- PostgreSQL instalado neste computador, com a senha do administrador dele (`postgres`).
- O `.venv` do projeto. O que faltar do servidor é instalado nele.
- O arquivo do mosaico Landsat do Brasil e a pasta do modelo do terreno: são de quem instala.
- Os dois modelos de IA, DISK + LightGlue e LoFTR, não precisam: deixe a pasta em branco e o sistema baixa, confere o SHA-256 e instala em `modelos`, na pasta da instalação. O LoFTR leva alguns minutos e usa uns 3 GB só enquanto é preparado. Quem já tem os arquivos aponta a pasta.

## Instalar

```powershell
.\infra\server\instalar.ps1
```

Pergunta o idioma, o nome deste computador na rede, as pastas, a senha do administrador do DSGeorref e a do PostgreSQL. Se algo estiver errado, ele diz o motivo na hora. Rodar de novo continua de onde parou, com as respostas já dadas.

A instalação fica em `C:\DSGeorref-servidor` (`-Pasta` muda), fora do repositório:

| Arquivo | O que é |
|---|---|
| `servidor.json` | endereço, idioma, pastas e banco, sem nenhuma senha |
| `segredos.json` | senha do banco e chaves; sem ele o servidor não abre |
| `certificado.cer` | o certificado do endereço, para os outros computadores aceitarem |
| `certificado.key` | a chave dele, que não sai daqui |
| `brasao.png` | opcional: o brasão que aparece ao lado do nome na tela de entrar; coloque aqui e recarregue a página |
| `recuperacao-do-administrador.txt` | o código para o administrador que esqueceu a senha; guarde uma cópia fora do computador e apague |

## Ligar

```powershell
.\infra\server\iniciar.ps1              # fica ligado enquanto a janela estiver aberta
.\infra\server\iniciar.ps1 -Conferir    # só diz o que falta
```

Os outros computadores precisam que a porta seja liberada uma vez; o comando aparece no fim da instalação. Na primeira visita o navegador avisa que não conhece o certificado. Para não avisar mais, instale o `certificado.cer` naquele computador em "Autoridades de Certificação Raiz Confiáveis".

## As telas

O endereço da instalação abre a tela de entrar. O administrador cria as contas em Minha conta → Administração: cada pessoa recebe uma senha provisória e a troca na primeira entrada. As telas já vêm prontas no repositório (`src/frontend/dist`); este computador não precisa de Node.

Quem esqueceu a senha pede outra ao administrador. Se for o administrador, com o código de recuperação guardado na instalação:

```powershell
.\infra\server\recuperar.ps1
```

## Projetos e lotes

A primeira tela mostra os projetos e a fila. Cada projeto é privado, só de quem o criou e das pessoas que ele escolher, ou público, visto por todos os cadastrados.

Em Novo lote, "Escolher pasta" abre a janela do Windows quando o navegador está neste computador; de outro, a tela mostra os discos daqui. Também dá para escrever o endereço. Fotos em outro disco são copiadas para o disco da pasta de saída enquanto o lote roda, e a cópia é apagada no fim. Endereços de rede (`\\outro\pasta`) ainda não são aceitos; um disco de rede com letra, sim. Quem sabe a região aproximada pode dizer o município ou a folha do mapa: a busca começa ali e só vai ao Brasil inteiro se não achar.

O nome do lote abre a página dele: as etapas, o tempo de cada uma e o mapa. Enquanto a busca roda, ele mostra as folhas do Brasil já vistas; depois, as fotos localizadas.

"Apagar lote" aparece quando o lote está parado, para quem pode modificar o projeto; "Apagar projeto", para o dono, em Editar. Os arquivos gerados só saem do disco se a opção for marcada, e as fotos originais nunca saem.

Cada lote termina na pasta `entrega`, dentro da pasta dele: as GeoTIFFs em EPSG:4674, a tabela de todas as fotos com os endereços e o motivo de cada uma que não deu. Junto das GeoTIFFs vem um PDF para imprimir e colar na caixa das fotografias, com a folha MI. Na tela, o lote terminado mostra cada foto e baixa os arquivos; **Histórico** acha os lotes por folha e baixa os que forem marcados: uma de cada foto, a melhor, ou todas, separadas por lote. **Revisar** mostra, uma a uma, as fotos que o sistema deixou para uma pessoa, sobre a imagem de satélite; as recusadas saem das georreferenciadas, sem ser apagadas.

O servidor processa um lote por vez, por ordem de chegada, com os roteiros de `infra/lots`. Se for desligado no meio, o lote continua quando ele ligar de novo, a partir do que já estava pronto. Na pasta de cada lote, `registro.txt` guarda tudo o que os roteiros disseram.

Um lote feito fora do servidor, com os roteiros de `infra/lots`, entra pronto com um comando, sem processar nada (ADR-091). Crie antes o projeto na tela; apagar esse lote depois nunca apaga os arquivos dele:

```powershell
.\infra\server\importar-lote.ps1 -Lote E:\lote_resultados -Fotos E:\fotos -Projeto "Campo Grande" -Nome "Lote 1"
```

## Cenas de satélite guardadas

As cenas que um lote baixa ficam em `cenas-guardadas`, na pasta de saída, e servem aos próximos lotes da mesma região. Na pasta do lote elas aparecem também, sem ocupar de novo. Antes de usar uma, o sistema confere se ela não se estragou; se for o caso, baixa de novo. Não mude nem apague nada nessa pasta à mão.

Em Administração, a lista mostra o tamanho de cada cena e os lotes que a usam, e deixa apagar. Se um lote não couber no disco, as que nenhum lote usa saem sozinhas, só o necessário. Apagar um lote com os arquivos não apaga as cenas.

Para aproveitar as cenas que os lotes anteriores já baixaram, uma vez só, sem lote rodando:

```powershell
.\infra\server\guardar-cenas.ps1
.\infra\server\guardar-cenas.ps1 -Lotes E:\lote_resultados    # também os de outra pasta, no mesmo disco
```

## Mudar

- **Só as pastas:** na tela Administração, em Mudar pastas.

- **Endereço, idioma ou pastas:** rode `instalar.ps1` de novo. As contas ficam; se o endereço mudar, sai um certificado novo.
- **Regras de senha e sessão:** `seguranca-0.1.0.json` e `tentativas-de-login-0.1.0.json`.

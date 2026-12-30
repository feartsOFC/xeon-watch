# Changelog

Formato: [SemVer](https://semver.org/lang/pt-BR/). Mais nova em cima.

## [1.6.0] — 29/12/2026

### Novo
- **Fonte, gabinete e SSD entram na busca e no total do servidor.**
  - SSD: 480 a 512 GB, SATA 2,5" ou M.2 2280, novo e de marca conhecida, **sem exigir cache DRAM** (KaBuM e Shopee).
    É uma categoria nova: o menor preço do SSD antigo, que exigia DRAM, não é comparado com ele.
  - Fonte: 550 a 750 W, 80 Plus Bronze ou melhor, nova e de marca conhecida (KaBuM e Shopee).
  - Gabinete: ATX, com ventoinhas ou frente mesh e baia de 3,5" confirmada na descrição (só KaBuM). Quem declara
    menos de 155 mm de altura para o cooler fica de fora.
- 5 testes (52 no total).

### Mudou
- O total "Sem HD" agora é placa + CPU + 64 GB + SSD + cooler + fonte + gabinete, então sobe em relação às coletas antigas.
  Placa de vídeo fica fora: a instalação será headless ou com uma placa emprestada.

### Corrigido
- Um ventilador de VRM de ~R$ 46 "para MR9A Pro Max" passava por placa-mãe e deixava o total baixo demais.

## [1.5.0] — 14/12/2026

### Mudou
- **Shopee com segunda rodada.** Quando a API da Shopee responde "System Error" em rajada, o que falhou ou ficou de
  fora volta numa segunda rodada 5 minutos depois (uma vez só). Antes, se as 3 primeiras buscas falhavam, a Shopee
  inteira ficava fora daquela coleta — aconteceu em 4 das 7 coletas das 11h entre 07 e 13/12.
- **As três lojas são consultadas ao mesmo tempo** (Shopee, AliExpress e KaBuM). Antes a AliExpress e a KaBuM
  esperavam a Shopee terminar; a coleta fica ~1,5 min mais curta. Um erro inesperado numa loja não derruba as outras.

### Corrigido
- Uma loja que passasse do tempo limite derrubava a coleta inteira com erro. Agora o limite é de 60 min (a segunda
  rodada pode passar dos 30 min antigos) e, se estourar, a coleta segue com o que já chegou.

### Novo
- 7 testes (47 no total): segunda rodada da Shopee, Ctrl+C, lojas em paralelo e tempo limite.

## [1.4.0] — 10/12/2026

### Mudou
- **SSD saiu da busca.** Já temos um SSD M.2 de 512 GB para o servidor, então a categoria `ssd` foi removida do
  `config.json` (buscas na KaBuM, Shopee e AliExpress) e o SSD não entra mais no total do servidor nem no resumo do
  Discord. O total "Sem HD" agora é placa + CPU + 64 GB + cooler.
- O histórico de preços do SSD continua no banco; só não é mais coletado nem mostrado.

### Novo
- Teste que garante que o SSD não volta à busca nem ao total (40 testes no total).

## [1.3.2] — 08/12/2026

### Novo
- 13 testes a mais (39 no total), sem mudança no programa:
  - **Imposto estimado da AliExpress**: faixa de 20% até US$ 50, faixa de 60% − US$ 20 acima, ICMS por dentro, o
    dólar mudando a faixa, custo nunca menor que o preço, e oferta da AliExpress/com faixa de preços fora do ranking 🇧🇷.
  - **Aviso de queda de preço** pelo caminho real da coleta: 1ª coleta só grava o mínimo; queda acima de 3% avisa
    (com "−5,0%" e o preço anterior); queda pequena atualiza o mínimo sem avisar; alta não mexe no mínimo; importado
    mais barato não avisa nem vira mínimo; `--sem-discord` grava sem mandar.

### Observação
- Os testes deixam registrado que quedas pequenas seguidas (ex.: 2% por coleta) atualizam o mínimo e **nunca** geram
  aviso, mesmo somando 10%. É o comportamento atual, não foi mudado.

## [1.3.1] — 08/12/2026

### Corrigido
- A NIC mais barata do primeiro resumo com a categoria era um **espelho traseiro (IO shield)** de R$ 54 da AliExpress,
  não uma placa. Espelhos, suportes e viseiras avulsos ficam de fora, e também as placas de encaixe próprio de servidor
  (ML2, OCP, "placa filha"/rNDC), que não entram num slot PCIe comum.
- Testes da NIC com títulos reais da Shopee e da AliExpress de 08/12 (7 recusados, 4 aceitos).

## [1.3.0] — 08/12/2026

### Novo
- **Placa de rede Intel (opcional).** Categoria `nic` no `config.json`: i350 (T2/T4), i210 e similares de 1 GbE com
  driver `igb`, na Shopee e na AliExpress. 2.5G (i225/i226), 10G, SFP, USB e mini PCs ficam de fora.
- O resumo ganhou a linha **"HD mais barato + NIC Intel"**, com o preço e o link da NIC. A NIC fica **fora** dos
  totais "Sem HD", "Com HD mais barato" e "Com HD melhor R$/TB", porque é uma compra opcional.
- 4 testes a mais (26 no total): filtro de títulos da NIC, NIC fora do total, conta da linha nova e resumo com e sem NIC.

## [1.2.0] — 04/12/2026

### Mudou
- **Mercado Livre removido.** Desde 23/11 a API do ML recusa as ofertas para apps de terceiros (403
  `ResourceDeprecated`, mesmo com todas as permissões liberadas), então a loja só gerava aviso. Saíram o código, as
  buscas do `config.json` e a dependência do `mlauth` da plataforma. Um `config.json` antigo com buscas
  `mercadolivre` continua funcionando: a loja é ignorada com uma linha no log.
- "Menor já visto" que era do Mercado Livre é refeito sozinho com as lojas que ficaram (só ofertas 🇧🇷); a categoria
  que só tinha mínimo do ML fica sem mínimo até a próxima coleta.
- Aviso de loja vazia só quando ela vem vazia em **duas coletas seguidas**. A Shopee devolve "System Error" em rajadas
  quase toda manhã e uma coleta vazia sozinha não é problema. Coleta toda zerada continua avisando sempre.

### Corrigido
- O resumo das 22h quebrava (`could not convert string to float: '5.6601 sem=mercadolivre'`) sempre que alguma loja
  vinha vazia, e o resumo do dia não chegava ao Discord (03/12).

### Novo
- 10 testes a mais (22 no total): resumo com loja vazia no `obs` (caminho real do cron das 22h), aviso só na 2ª coleta
  vazia, `config.json` sem Mercado Livre, config antigo com loja que saiu, todas as lojas consultadas e mínimo refeito.

## [1.1.1] — 02/12/2026

### Novo
- `tests/`: 12 testes de unidade sem rede (`python3 -m unittest discover -s tests -t .`): Mercado Livre parando no
  5º 403 (404 não conta, oferta boa zera a contagem), aviso de loja vazia 1× por dia, coleta zerada tentando de novo,
  leitura da capacidade de RAM/HD nos títulos e as categorias do `config.json`.

## [1.1.0] — 02/12/2026

### Novo
- Aviso no Discord quando uma loja vem **sem nenhuma oferta** na coleta (no máximo 1× por dia para o mesmo conjunto de
  lojas), com o motivo quando se sabe. Antes uma loja inteira podia sumir do resumo em silêncio.
- Coleta toda zerada (ex.: internet/DNS fora) tenta de novo depois de 30 min; se zerar de novo, avisa.

### Mudou
- Mercado Livre: 5 recusas 401/403 seguidas nas ofertas = o ML bloqueou o acesso do app → para na hora (antes eram
  ~500 chamadas e 500 linhas de erro no log por rodada) e diz o motivo no aviso.
- A tabela `execucoes` anota no campo `obs` as lojas que vieram vazias (`sem=…`).

## [1.0.0] — 29/11/2026
Primeira versão marcada; é o que roda em produção hoje.

### Novo
- Roda fora deste homelab: lojas que dependem da plataforma local são puladas com aviso.
- Guia de instalação, relatório real e aviso de queda no README.
- HD de 4 TB+ (sem SAS) com a opção mais barata de cada tamanho; total do servidor com e sem HD.
- Preços das peças em Mercado Livre, KaBuM, Shopee e AliExpress (com imposto estimado), avisos no Discord (26/11).

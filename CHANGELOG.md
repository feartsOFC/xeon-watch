# Changelog

Formato: [SemVer](https://semver.org/lang/pt-BR/). Mais nova em cima.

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

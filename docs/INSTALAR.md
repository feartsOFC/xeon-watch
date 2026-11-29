# Instalar o xeon-watch

Acompanha o preço de uma lista de peças (aqui, as do próximo servidor: placa X99, Xeon E5-2680 v4, 64 GB ECC,
SSD, HD e cooler) em lojas brasileiras, guarda o histórico num SQLite e avisa no Discord quando aparece um preço
menor que o menor já visto. Duas vezes por dia manda também um resumo com o total do servidor.

![Exemplo do aviso no Discord](img/aviso-queda.png)

## O que precisa

- Linux com **Python 3** (só a biblioteca padrão; não tem `pip install`) e `cron`.
- Um **webhook do Discord** (opcional: sem ele, os resultados ficam só no banco e no log).

## Passo a passo

```bash
sudo git clone https://github.com/feartsOFC/xeon-watch /opt/xeon-watch
cd /opt/xeon-watch && sudo mkdir -p data

# webhook (opcional)
echo 'XW_DISCORD_WEBHOOK=COLE_AQUI_A_URL_DO_WEBHOOK' | sudo tee webhook.env >/dev/null
sudo chmod 600 webhook.env

# primeira coleta, sem mandar nada para o Discord
sudo python3 watch.py coletar --sem-discord
sudo python3 watch.py relatorio          # o melhor de cada peça agora
```

Se estiver tudo certo, ligue o agendamento (11h coleta, 22h coleta + resumo) e o rodízio do log:

```bash
sudo cp extras/cron-xeon-watch /etc/cron.d/xeon-watch
sudo cp extras/logrotate-xeon-watch /etc/logrotate.d/xeon-watch
```

## Escolher as lojas

| Loja | Fora deste homelab |
|---|---|
| **KaBuM!** | funciona direto (busca pública do site) |
| **Shopee** e **AliExpress** | usam os coletores de outra aplicação daqui (`/opt/affiliate-platform`). Sem ela, o `watch.py` pula essas lojas e escreve um aviso no log; tire as buscas `shopee`/`aliexpress` do `config.json` para ficar sem o aviso |
| **Mercado Livre** | usa um token OAuth guardado em `/opt/mercadolivre-auth`. Sem ele a loja é pulada. Para ligar: crie um app em developers.mercadolivre.com.br e troque `ml_token()`/`_ml_get()` no `watch.py` pelo seu OAuth (a busca geral `/sites/MLB/search` responde 403; o código usa `products/search` + `products/{id}/items`) |

## Escolher as peças

Tudo fica no `config.json`, em `categorias`. Cada peça tem:

- `nome` e `unidade`: preço do item (`kit`, `placa`, `cpu`, `ssd`, `cooler`), `por_gb` (RAM, comparada pelo
  conjunto de 64 GB) ou `por_tb` (HD, ranking por R$/TB);
- `buscas` por loja (o texto pesquisado em cada uma);
- regras de título (expressões em minúsculas e sem acento) para aceitar só o anúncio certo e descartar o resto
  (acessórios, peças parecidas, lotes).

Depois de editar, rode `python3 watch.py coletar --sem-discord` e confira com `python3 watch.py relatorio`.

Outros ajustes no mesmo arquivo: `alerta_queda_minima` (0.03 = avisa a partir de 3 % abaixo do menor já visto) e
`importacao` (impostos estimados para itens importados da AliExpress).

## Onde ficam as coisas

| | |
|---|---|
| `data/precos.db` | SQLite com as execuções, os anúncios e o menor preço de cada peça |
| `/var/log/xeon-watch.log` | log de cada coleta |
| `webhook.env` | a URL do webhook (fora do git) |

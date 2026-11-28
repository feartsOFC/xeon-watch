# xeon-watch

Observa o preço das peças de um servidor (placa X99 MR9A Pro Max, Xeon E5-2680 v4, 64 GB DDR4, SSD, HD ≥ 8 TB,
cooler) em lojas brasileiras. Grava tudo num SQLite e avisa no Discord quando algo cai.

- **Lojas**: Mercado Livre (API oficial: catálogo → ofertas de cada produto), KaBuM (página pública de busca),
  Shopee e AliExpress (APIs de afiliado).
- **Regras por categoria** em `config.json`: buscas por loja, regex de título obrigatório/proibido, faixa de preço.
  HD é comparado por **R$/TB**; anúncios com várias capacidades no mesmo título são ignorados.
- **AliExpress com imposto estimado** (Remessa Conforme: II 20%/60% + ICMS 20%), porque a API vem sem imposto.
- **Discord**: aviso de queda ≥ 3% e resumo diário em embeds (melhor de cada categoria e o total do servidor sem HD, com o HD mais barato e com o HD de melhor R$/TB; HD de 4 TB+ CMR SATA, com a opção mais barata de cada tamanho).

## Uso

```bash
python3 watch.py coletar                 # coleta, grava, avisa quedas
python3 watch.py coletar --resumo        # idem + resumo do dia no Discord
python3 watch.py coletar --sem-discord   # só grava
python3 watch.py relatorio [--discord]   # melhor de cada categoria agora
```

Cron (`extras/cron-xeon-watch`): 11h coleta, 22h coleta + resumo. Log com logrotate (`extras/logrotate-xeon-watch`).

## Hospedar

Só precisa de Python 3 (biblioteca padrão).

1. Copie a pasta para `/opt/xeon-watch`, crie `data/` e o `webhook.env` com uma linha
   `XW_DISCORD_WEBHOOK=https://discord.com/api/webhooks/...` (`chmod 600`). Sem webhook, ele só grava e mostra no log.
2. Ajuste `config.json` às peças que você quer acompanhar.
3. `sudo cp extras/cron-xeon-watch /etc/cron.d/xeon-watch && sudo cp extras/logrotate-xeon-watch /etc/logrotate.d/xeon-watch`.

**Dependências deste homelab** (fora do repositório): Shopee e AliExpress rodam os coletores da plataforma de
afiliados (`/opt/affiliate-platform`, `docker compose run`, só leitura), e o Mercado Livre usa o cofre de token
compartilhado (`/opt/mercadolivre-auth` + `mlauth.py` da plataforma). Fora daqui:
- o `import mlauth` está no topo do `watch.py`: **sem a plataforma o script não abre**. Remova esse import e faça
  `ml_token()` levantar erro (o ML é pulado com um aviso no log); KaBuM não precisa de nada;
- Shopee e AliExpress usam `docker compose run` na pasta da plataforma: sem ela, tire essas lojas do `config.json`;
- para o ML, crie um app em developers.mercadolivre.com.br e troque `ml_token()`/`_ml_get()` em `watch.py` por um
  OAuth próprio (a busca geral `/sites/MLB/search` dá 403; o app usa `products/search` + `products/{id}/items`).

## Neste homelab

CT202 (10.0.77.32), `/opt/xeon-watch`; banco `data/precos.db`; log `/var/log/xeon-watch.log`; avisos no canal
de compras do Discord. É o acompanhamento do plano de migração do host (iMac → Xeon). Documentação:
`/opt/homelab-memory/services/ct202-affiliate-platform.md` (seção xeon-watch).

---
Projetado e operado por feartsOFC. O Claude Code ajudou na investigação e na manutenção.

# xeon-watch

Observa o preço das peças de um servidor (placa X99 MR9A Pro Max, Xeon E5-2680 v4, 64 GB DDR4, SSD de ~512 GB, HD ≥ 4 TB,
cooler, fonte, gabinete e, como opcional, uma placa de rede Intel i350/i210) em lojas brasileiras. Grava tudo num SQLite e avisa no Discord quando algo cai.

- **Lojas**: KaBuM (página pública de busca), Shopee e AliExpress (APIs de afiliado). O Mercado Livre saiu na
  v1.2.0: a API dele deixou de entregar as ofertas para apps de terceiros (403 `ResourceDeprecated`).
- **Regras por categoria** em `config.json`: buscas por loja, regex de título obrigatório/proibido, faixa de preço.
  HD é comparado por **R$/TB**; anúncios com várias capacidades no mesmo título são ignorados.
- **AliExpress com imposto estimado** (Remessa Conforme: II 20%/60% + ICMS 20%), porque a API vem sem imposto.
- **Discord**: aviso de queda ≥ 3% e resumo diário em embeds (melhor de cada categoria e o total do servidor sem HD, com o HD mais barato, com o HD mais barato + NIC Intel opcional e com o HD de melhor R$/TB; HD de 4 TB+ CMR SATA, com a opção mais barata de cada tamanho).

## Uso

```bash
python3 watch.py coletar                 # coleta, grava, avisa quedas
python3 watch.py coletar --resumo        # idem + resumo do dia no Discord
python3 watch.py coletar --sem-discord   # só grava
python3 watch.py relatorio [--discord]   # melhor de cada categoria agora
```

Cron (`extras/cron-xeon-watch`): 11h coleta, 22h coleta + resumo. Log com logrotate (`extras/logrotate-xeon-watch`).

| `relatorio --discord` (real, 29/11, recortado) | Aviso de queda (ilustração) |
|---|---|
| ![Relatório no Discord](docs/img/relatorio.png) | ![Aviso de queda no Discord](docs/img/aviso-queda.png) |

## Hospedar

Só precisa de Python 3 (biblioteca padrão). Passo a passo, como escolher as lojas e as peças:
[docs/INSTALAR.md](docs/INSTALAR.md). Fora deste homelab o KaBuM! funciona direto; Shopee e AliExpress
dependem de serviços daqui e são pulados com um aviso no log até você ligar os seus.

## Neste homelab

CT202 (10.0.77.32), `/opt/xeon-watch`; banco `data/precos.db`; log `/var/log/xeon-watch.log`; avisos no canal
de compras do Discord. É o acompanhamento do plano de migração do host (iMac → Xeon). Documentação:
`/opt/homelab-memory/services/ct202-affiliate-platform.md` (seção xeon-watch).

---
Projetado e operado por feartsOFC. O Claude Code ajudou na investigação e na manutenção.

Histórico de versões: [CHANGELOG.md](CHANGELOG.md).

## Testes

```bash
python3 -m unittest discover -s tests -t .
```

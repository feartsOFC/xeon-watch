"""Busca na API de afiliados da Shopee (roda dentro da imagem shopee_collector).
Só leitura: não grava no banco da plataforma. Entrada: env XW_QUERIES (JSON lista).
Saída: uma linha JSON por produto no stdout.
A API devolve 10000 "System Error" em rajadas: espera 60 s e tenta de novo; com 3
erros seguidos desiste da Shopee nesta rodada para não disputar cota com a plataforma."""
import json, os, sys, time
from client import get_client, PRODUCT_FIELDS
from saapi.queries.product_offer_v2 import ProductOfferV2SortType

c = get_client()
erros_seguidos = 0
for q in json.loads(os.environ["XW_QUERIES"]):
    if erros_seguidos >= 3:
        print(f"[shopee] erro: 3 falhas seguidas, pulando o resto ({q} em diante)", file=sys.stderr)
        break
    for tentativa in (1, 2):
        try:
            r = c.queries.product_offer_v2(
                {"keyword": q, "limit": 30, "sortType": ProductOfferV2SortType.RELEVANCE_DESC},
                {"nodes": PRODUCT_FIELDS})
            for n in r.get("nodes", []):
                print(json.dumps({
                    "loja": "shopee", "busca": q, "id": str(n.get("itemId")),
                    "titulo": n.get("productName") or "", "preco": float(n.get("priceMin") or 0),
                    "preco_max": float(n.get("priceMax") or 0) or None,
                    "url": n.get("productLink") or "", "vendas": int(n.get("sales") or 0),
                    "nota": n.get("ratingStar"), "vendedor": n.get("shopName") or "",
                    "imagem": n.get("imageUrl") or "",
                }, ensure_ascii=False), flush=True)
            erros_seguidos = 0
            break
        except (Exception, BaseException) as e:  # SaAPIError herda de BaseException
            if isinstance(e, KeyboardInterrupt):
                raise
            print(f"[shopee] erro em '{q}' (tentativa {tentativa}): {e}", file=sys.stderr)
            if tentativa == 2:
                erros_seguidos += 1
            else:
                time.sleep(60)
    time.sleep(5)

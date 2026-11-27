"""Busca na API de afiliados da AliExpress (roda dentro da imagem aliexpress_collector).
Só leitura: não grava no banco da plataforma. Entrada: env XW_QUERIES (JSON lista).
Saída: uma linha JSON por produto no stdout."""
import json, os, sys, time
from aliexpress_api import models
from client import get_client

c = get_client()
for q in json.loads(os.environ["XW_QUERIES"]):
    for tentativa in (1, 2):
        try:
            r = c.get_products(keywords=q, page_size=50, ship_to_country="BR",
                               sort=models.SortBy.LAST_VOLUME_DESC)
            for p in r.products or []:
                print(json.dumps({
                    "loja": "aliexpress", "busca": q, "id": str(p.product_id),
                    "titulo": p.product_title, "preco": float(p.target_sale_price),
                    "preco_max": None, "url": f"https://pt.aliexpress.com/item/{p.product_id}.html",
                    "vendas": int(getattr(p, "lastest_volume", 0) or 0),
                    "nota": getattr(p, "evaluate_rate", None), "vendedor": getattr(p, "shop_name", ""),
                    "imagem": getattr(p, "product_main_image_url", "") or "",
                }, ensure_ascii=False), flush=True)
            break
        except Exception as e:  # 405 "result is empty" = busca sem resultado
            msg = str(e)
            if "empty" in msg:
                break
            print(f"[aliexpress] erro em '{q}' (tentativa {tentativa}): {msg}", file=sys.stderr)
            time.sleep(5)
    time.sleep(3)

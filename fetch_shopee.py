"""Busca na API de afiliados da Shopee (roda dentro da imagem shopee_collector).
Só leitura: não grava no banco da plataforma. Entrada: env XW_QUERIES (JSON lista).
Saída: uma linha JSON por produto no stdout.
A API devolve 10000 "System Error" em rajadas: espera 60 s e tenta de novo; com 3
erros seguidos para a rodada, para não disputar cota com a plataforma.
Desde a v1.5.0 (14/12/2026) o que falhou ou ficou de fora volta numa SEGUNDA RODADA, depois de
5 min: às 11h as 3 primeiras buscas falhavam e a Shopee inteira ficava de fora da coleta (4 de 7
dias, 07–13/12). É o mesmo remédio do coletor da plataforma (05/12/2026)."""
import json, os, sys, time

PAUSA_ERRO_S = 60          # antes da 2ª tentativa da mesma busca
PAUSA_ENTRE_S = 5          # entre uma busca e outra
SEGUNDA_RODADA_S = 300     # antes de tentar de novo o que faltou (uma vez só)
MAX_ERROS_SEGUIDOS = 3


def item(q, n):
    return {
        "loja": "shopee", "busca": q, "id": str(n.get("itemId")),
        "titulo": n.get("productName") or "", "preco": float(n.get("priceMin") or 0),
        "preco_max": float(n.get("priceMax") or 0) or None,
        "url": n.get("productLink") or "", "vendas": int(n.get("sales") or 0),
        "nota": n.get("ratingStar"), "vendedor": n.get("shopName") or "",
        "imagem": n.get("imageUrl") or "",
    }


def rodada(buscar, queries, dormir=time.sleep, emitir=print, err=sys.stderr):
    """Roda as buscas em ordem; devolve as que não deram certo (falharam 2× ou ficaram de fora depois de
    MAX_ERROS_SEGUIDOS falhas seguidas). buscar(q) → lista de nodes da API (ou levanta exceção)."""
    pendentes, erros_seguidos = [], 0
    for i, q in enumerate(queries):
        if erros_seguidos >= MAX_ERROS_SEGUIDOS:
            print(f"[shopee] erro: {MAX_ERROS_SEGUIDOS} falhas seguidas, pulando o resto da rodada ({q} em diante)", file=err)
            pendentes += queries[i:]
            break
        for tentativa in (1, 2):
            try:
                for n in buscar(q):
                    emitir(json.dumps(item(q, n), ensure_ascii=False), flush=True)
                erros_seguidos = 0
                break
            except (Exception, BaseException) as e:  # SaAPIError herda de BaseException
                if isinstance(e, KeyboardInterrupt):
                    raise
                print(f"[shopee] erro em '{q}' (tentativa {tentativa}): {e}", file=err)
                if tentativa == 2:
                    erros_seguidos += 1
                    pendentes.append(q)
                else:
                    dormir(PAUSA_ERRO_S)
        dormir(PAUSA_ENTRE_S)
    return pendentes


def coletar(buscar, queries, dormir=time.sleep, emitir=print, err=sys.stderr):
    pendentes = rodada(buscar, queries, dormir, emitir, err)
    if pendentes:
        print(f"[shopee] aviso: {len(pendentes)} busca(s) sem resposta; segunda rodada em {SEGUNDA_RODADA_S} s", file=err)
        dormir(SEGUNDA_RODADA_S)
        pendentes = rodada(buscar, pendentes, dormir, emitir, err)
        if pendentes:
            print(f"[shopee] erro: {len(pendentes)} busca(s) sem resposta depois da segunda rodada", file=err)
    return pendentes


if __name__ == "__main__":
    from client import get_client, PRODUCT_FIELDS
    from saapi.queries.product_offer_v2 import ProductOfferV2SortType

    c = get_client()

    def buscar(q):
        r = c.queries.product_offer_v2(
            {"keyword": q, "limit": 30, "sortType": ProductOfferV2SortType.RELEVANCE_DESC},
            {"nodes": PRODUCT_FIELDS})
        return r.get("nodes", [])

    coletar(buscar, json.loads(os.environ["XW_QUERIES"]))

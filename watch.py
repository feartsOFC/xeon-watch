#!/usr/bin/env python3
"""xeon-watch — observa preços das peças do servidor Xeon (CT202).

Lojas: Shopee e AliExpress pelas APIs de afiliado já configuradas na plataforma (só leitura, via
`docker compose run` das imagens dos coletores, sem gravar no banco dela) e KaBuM pela página pública de busca.
O Mercado Livre saiu em 04/12/2026: desde 23/11 a API recusa as ofertas para apps de terceiros
(403 ResourceDeprecated) e não há como liberar pelo portal.

Uso:
  watch.py coletar [--resumo] [--sem-discord]   coleta, grava no SQLite, avisa quedas
  watch.py relatorio [--discord]                mostra o melhor de cada categoria
"""
import json, os, re, sqlite3, subprocess, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
DB = os.path.join(BASE, "data", "precos.db")
PLAT = "/opt/affiliate-platform"
TZ = timezone(timedelta(hours=-3))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"


def log(msg):
    print(f"{datetime.now(TZ):%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s)


def brl(v):
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- coleta
def rodar_api(servico, script, queries):
    if not queries:
        return []
    if not os.path.isdir(PLAT):  # fora deste homelab: sem os coletores da plataforma, a loja é pulada
        log(f"[{servico}] pulado: {PLAT} não existe (tire a loja do config.json para não ver este aviso)")
        return []
    cmd = ["docker", "compose", "run", "--rm", "--no-deps", "-T",
           "-e", "XW_QUERIES=" + json.dumps(queries, ensure_ascii=False),
           "-v", f"{BASE}/{script}:/app/{script}:ro", servico, script]
    try:
        p = subprocess.run(cmd, cwd=PLAT, capture_output=True, text=True, timeout=API_TIMEOUT_S)
        stdout, stderr = p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:  # antes derrubava a coleta inteira; agora fica com o que já veio
        para_txt = lambda b: (b.decode("utf-8", "ignore") if isinstance(b, bytes) else b) or ""
        stdout, stderr = para_txt(e.stdout), para_txt(e.stderr)
        log(f"[{servico}] passou de {API_TIMEOUT_S // 60} min; uso o que chegou até aqui")
        p = None
    for linha in stderr.splitlines():
        if "[" in linha and ("erro" in linha or "aviso" in linha):
            log(linha.strip())
    if p is not None and p.returncode != 0:
        log(f"[{servico}] saiu com código {p.returncode}: {stderr.strip()[-300:]}")
    out = []
    for linha in stdout.splitlines():
        if linha.startswith("{"):
            try:
                out.append(json.loads(linha))
            except json.JSONDecodeError:
                pass
    return out


def marcas_descricao(texto):
    """Marca no título o que só aparece na descrição: soquete 2011 e heatpipes (cooler), baia de HD e altura
    máxima do cooler (gabinete)."""
    desc = norm(re.sub(r"<[^>]+>", " ", texto or ""))
    m = ""
    if "2011" in desc:
        m += " [2011 na descricao]"
    hp = re.search(r"\b(\d{1,2})\s*(?:x\s*)?(?:heat\s*-?\s*pipes?|tubos de calor|tubos de cobre)", desc)
    if hp:
        m += f" [{hp.group(1)}hp na descricao]"
    if re.search(r"(baias?|hdds?|hds?|discos?)\b[^.;]{0,25}\b3[.,]5|\b3[.,]5\s*(\"|''|”|pol\w*)?\s*(hdds?|hds?)\b", desc):
        m += " [baia 3,5 na descricao]"
    alt = (re.search(r"altura max\w*\.? (?:do |para |de )*(?:air )?cooler[^0-9]{0,30}(\d{3})\s*mm", desc)
           or re.search(r"cpu coolers? de ate (\d{3})\s*mm|cooler de cpu de (\d{3})\s*mm", desc))
    if alt:
        m += f" [cooler ate {next(g for g in alt.groups() if g)}mm na descricao]"
    return m


def kabum(slug, socket_desc):
    url = f"https://www.kabum.com.br/busca/{slug}?page_size=100"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR"})
    html = urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "ignore")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    data = json.loads(m.group(1))["props"]["pageProps"]["data"]
    if isinstance(data, str):
        data = json.loads(data)
    itens = (data.get("catalogServer") or {}).get("data") or []
    out = []
    for i in itens:
        if not i.get("available"):
            continue
        preco = float(i.get("priceWithDiscount") or i.get("price") or 0)
        titulo = i.get("name") or ""
        if socket_desc:
            titulo += marcas_descricao(i.get("description"))
        out.append({"loja": "kabum", "busca": slug, "id": str(i["code"]), "titulo": titulo,
                    "preco": preco, "preco_max": None,
                    "url": f"https://www.kabum.com.br/produto/{i['code']}/{i.get('friendlyName','')}",
                    "vendas": int(i.get("ratingCount") or 0), "nota": i.get("averageRating"),
                    "vendedor": i.get("sellerName") or "KaBuM!",
                    "imagem": i.get("thumbnail") or i.get("image") or ""})
    return out


# ---------------------------------------------------------------- lojas
LOJAS = ("shopee", "aliexpress", "kabum")   # o que buscar_todas() sabe consultar
MOTIVO_VAZIA = {}         # loja → por que veio sem nada (vai no aviso do Discord)


def dolar():
    try:
        req = urllib.request.Request("https://economia.awesomeapi.com.br/json/last/USD-BRL",
                                     headers={"User-Agent": "xeon-watch"})
        return float(json.load(urllib.request.urlopen(req, timeout=15))["USDBRL"]["bid"])
    except Exception as e:
        log(f"dólar indisponível ({e}); usando reserva do config")
        return CFG["importacao"]["usd_brl_reserva"]


def custo_importado(preco, usd):
    """Estimativa Remessa Conforme: II sobre o valor, ICMS 'por dentro'."""
    imp = CFG["importacao"]
    v_usd = preco / usd
    if v_usd <= 50:
        ii = preco * imp["ii_ate_50_usd"]
    else:
        ii = max(0.0, preco * imp["ii_acima_50_usd"] - imp["deducao_usd_acima_50"] * usd)
    return (preco + ii) / (1 - imp["icms"])


# ---------------------------------------------------------------- classificação
def capacidade_ram(t):
    m = re.search(r"(\d+)\s*x\s*(\d+)\s*gb", t) or re.search(r"(\d+)\s*pcs?\s*x?\s*(\d+)\s*gb", t)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return a * b if b in (8, 16, 32, 64) else None
    m = re.search(r"\b(8|16|32|64)\s*gb\b", t)
    if not m:
        return None
    gb = int(m.group(1))
    k = re.search(r"kit (?:com |de )?(\d) (?:pentes|modulos|unidades|pecas)", t)
    return gb * int(k.group(1)) if k else gb


def capacidade_hd(t):
    m = re.search(r"\b(\d{1,2})\s*tb\b", t)
    return int(m.group(1)) if m and 1 <= int(m.group(1)) <= 30 else None


def classificar(cat_id, cat, item, usd):
    t = norm(item["titulo"])
    if not all(re.search(p, t) for p in cat["incluir"]):
        return None
    if any(re.search(p, t) for p in cat.get("excluir", [])):
        return None
    if item["preco"] <= 0:
        return None
    if cat_id in CFG.get("ignorar_varias_capacidades", []):
        caps = set(re.findall(r"\b(\d{1,4})\s*(gb|tb)\b", t))
        if cat_id == "hdd":
            caps = {c for c in caps if c[1] == "tb"}
        if cat_id == "ram":
            caps = {c for c in caps if c[0] in ("4", "8", "16", "32", "64")}
            if re.search(r"\d\s*x\s*\d+\s*gb", t):
                caps = set()
        if cat_id == "ssd512":  # "SATA 6Gb/s" não é capacidade
            caps = {c for c in caps if c[1] == "tb" or int(c[0]) >= 60}
        if len(caps) > 1:
            return None
    flags = []
    if item["loja"] == "aliexpress":
        flags.append("importado")
        flags.append("variacao_mais_barata")
        efetivo = custo_importado(item["preco"], usd)
    else:
        efetivo = item["preco"]
        if item.get("preco_max") and item["preco_max"] > item["preco"] * 1.02:
            flags.append("faixa_de_precos")
    if any(w in t for w in ("usado", "usada", "recondicionado", "refurbished", "seminovo", "saude", "pouco uso", "vitrine")):
        flags.append("usado")
    valor_un, detalhe = efetivo, ""
    if cat["unidade"] == "por_gb":
        gb = capacidade_ram(t)
        if not gb:
            return None
        valor_un = efetivo / gb * cat.get("alvo_gb", 64)
        detalhe = f"{gb} GB"
    elif cat["unidade"] == "por_tb":
        tb = capacidade_hd(t)
        if not tb or tb < cat.get("min_tb", 0):
            return None
        valor_un = efetivo / tb
        detalhe = f"{tb} TB"
    return dict(item, cat=cat_id, efetivo=round(efetivo, 2), valor_un=round(valor_un, 2),
                detalhe=detalhe, flags=",".join(flags))


def confiavel(o):
    """Entra no ranking 'Brasil': nacional, preço sem ambiguidade de variação."""
    return "importado" not in o["flags"] and "faixa_de_precos" not in o["flags"]


# ---------------------------------------------------------------- banco
def abrir_db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    con = sqlite3.connect(DB)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS execucoes(id INTEGER PRIMARY KEY, inicio TEXT, fim TEXT,
        brutos INTEGER, validos INTEGER, obs TEXT);
    CREATE TABLE IF NOT EXISTS ofertas(exec_id INTEGER, ts TEXT, cat TEXT, loja TEXT, item_id TEXT,
        titulo TEXT, preco REAL, preco_max REAL, efetivo REAL, valor_un REAL, detalhe TEXT,
        flags TEXT, vendas INTEGER, nota TEXT, vendedor TEXT, url TEXT);
    CREATE INDEX IF NOT EXISTS ix_ofertas_cat ON ofertas(cat, exec_id);
    CREATE INDEX IF NOT EXISTS ix_ofertas_item ON ofertas(loja, item_id);
    CREATE TABLE IF NOT EXISTS minimos(cat TEXT PRIMARY KEY, valor_un REAL, ts TEXT, loja TEXT,
        item_id TEXT, titulo TEXT);
    """)
    cols = [r[1] for r in con.execute("PRAGMA table_info(ofertas)")]
    if "imagem" not in cols:
        con.execute("ALTER TABLE ofertas ADD COLUMN imagem TEXT")
    limpar_minimos(con)
    return con


def limpar_minimos(con):
    """'Menor já visto' de loja que saiu (o Mercado Livre, 04/12/2026) não dá mais para comprar por aqui: refaz o
    mínimo da categoria só com as lojas de LOJAS (mesmo filtro 🇧🇷 de melhores()), a partir da data do mínimo antigo —
    ofertas de antes podem ser de quando as regras da categoria eram outras (ex.: SSD sem DRAM até 10/11).
    Sem oferta → apaga o mínimo."""
    marcas = ",".join("?" * len(LOJAS))
    velhas = con.execute(f"SELECT cat, ts FROM minimos WHERE loja NOT IN ({marcas})", LOJAS).fetchall()
    for cat, desde in velhas:
        r = con.execute(f"""SELECT valor_un, ts, loja, item_id, titulo FROM ofertas WHERE cat=? AND ts>=?
            AND loja IN ({marcas}) AND flags NOT LIKE '%importado%' AND flags NOT LIKE '%faixa_de_precos%'
            ORDER BY valor_un, ts LIMIT 1""", (cat, desde or "", *LOJAS)).fetchone()
        if r:
            con.execute("INSERT OR REPLACE INTO minimos VALUES (?,?,?,?,?,?)", (cat, *r))
        else:
            con.execute("DELETE FROM minimos WHERE cat=?", (cat,))
    if velhas:
        con.commit()
        log(f"menor já visto refeito sem as lojas que saíram: {', '.join(c for c, _ in velhas)}")


def dolar_da_obs(obs):
    """Campo obs de execucoes: 'usd=5.6601' e, desde a v1.1.0, ' sem=loja,loja'. Devolve o dólar (float) ou None."""
    m = re.search(r"usd=([\d.]+)", obs or "")
    return float(m.group(1)) if m else None


def vazias_da_obs(obs):
    m = re.search(r"sem=([\w,]+)", obs or "")
    return set(m.group(1).split(",")) if m else set()


def melhores(con, exec_id, cat, n=3, so_br=True):
    q = "SELECT * FROM ofertas WHERE exec_id=? AND cat=?"
    if so_br:
        q += " AND flags NOT LIKE '%importado%' AND flags NOT LIKE '%faixa_de_precos%'"
    else:
        q += " AND flags LIKE '%importado%'"
    con.row_factory = sqlite3.Row
    return [dict(r) for r in con.execute(q + " ORDER BY valor_un LIMIT ?", (exec_id, cat, n))]


# ---------------------------------------------------------------- discord
def webhook():
    f = os.path.join(BASE, "webhook.env")
    if not os.path.exists(f):
        return None
    for linha in open(f):
        if linha.startswith("XW_DISCORD_WEBHOOK="):
            return linha.split("=", 1)[1].strip() or None
    return None


def discord(texto=None, embeds=None):
    """Envia texto puro (partido em 1900) ou embeds (até 10 por mensagem, ≤ 6000 caracteres)."""
    url = webhook()
    if not url:
        log("sem webhook configurado; mensagem não enviada")
        return
    payloads = []
    if embeds:
        lote, tam = [], 0
        for e in embeds:
            n = len(json.dumps(e, ensure_ascii=False))
            if lote and (len(lote) == 10 or tam + n > 5500):
                payloads.append({"embeds": lote})
                lote, tam = [], 0
            lote.append(e)
            tam += n
        if lote:
            payloads.append({"embeds": lote})
    elif texto:
        payloads = [{"content": texto[i:i + 1900], "flags": 4} for i in range(0, len(texto), 1900)]
    for pl in payloads:
        pl.update({"username": "Xeon-watch", "allowed_mentions": {"parse": []}})
        req = urllib.request.Request(url, data=json.dumps(pl).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "xeon-watch"})
        try:
            urllib.request.urlopen(req, timeout=20)
        except urllib.error.HTTPError as e:
            log(f"falha ao enviar ao Discord: HTTP {e.code} {e.read()[:300]!r}")
        except Exception as e:
            log(f"falha ao enviar ao Discord: {e}")
        time.sleep(1)


# ---------------------------------------------------------------- embeds
COR_LOJA = {"shopee": 0xEE4D2D, "kabum": 0x0060B1, "aliexpress": 0xE62E04}
NOME_LOJA = {"shopee": "Shopee", "kabum": "KaBuM!", "aliexpress": "AliExpress"}
COR_NEUTRA, COR_QUEDA, COR_CAPA = 0x4F545C, 0x2ECC71, 0x5865F2
ICONE = {"kit": "📦", "placa": "🧩", "cpu": "🧠", "ram": "🧮", "ssd512": "💿", "hdd": "💽", "cooler": "❄️", "fonte": "⚡", "gabinete": "🗄️", "nic": "🔌"}
# ssd512 (29/12/2026) é categoria nova, sem exigir DRAM; a antiga "ssd" (com DRAM, até 10/12) fica só no histórico
AVULSAS = ("placa", "cpu", "ram", "ssd512", "cooler", "fonte", "gabinete")
PECAS_TOTAL = AVULSAS + ("hdd",)
ROTULO = {"placa": "placa", "cpu": "CPU", "ram": "64 GB", "ssd512": "SSD", "cooler": "cooler", "fonte": "fonte", "gabinete": "gabinete", "hdd": "HD", "nic": "NIC"}


def total_servidor(con, exec_id):
    """Servidor completo (placa+CPU+64 GB+SSD+cooler+fonte+gabinete+HD): melhor do Brasil; sem oferta BR, usa o importado estimado."""
    soma, partes, faltam, importados, hd = 0.0, [], [], [], None
    for cid in PECAS_TOTAL:
        un = CFG["categorias"][cid]["unidade"]
        o = (melhores(con, exec_id, cid, 1, True) or [None])[0]
        marca = ""
        if not o:
            o = (melhores(con, exec_id, cid, 1, False) or [None])[0]
            marca = "✈️"
            if o:
                importados.append(ROTULO[cid])
        if not o:
            faltam.append(ROTULO[cid])
            continue
        v = valor_compra(o, un)
        soma += v
        if cid == "hdd":
            hd = o
        partes.append(f"{ROTULO[cid]} {marca}{brl(v)}")
    return soma, partes, faltam, importados, hd


def hd_por_tamanho(con, exec_id):
    """HD mais barato de cada capacidade no Brasil (opções para baratear; o ranking principal segue por R$/TB)."""
    por = {}
    for o in melhores(con, exec_id, "hdd", 500, True):
        tb = int(o["detalhe"].split()[0])
        if tb not in por or o["efetivo"] < por[tb]["efetivo"]:
            por[tb] = o
    return [por[k] for k in sorted(por)]


def nic_opcional(con, exec_id):
    """NIC Intel (opcional, 08/12/2026): fora do total; só entra na linha 'HD mais barato + NIC'. Brasil primeiro."""
    return (melhores(con, exec_id, "nic", 1, True) or melhores(con, exec_id, "nic", 1, False) or [None])[0]


def linhas_total(soma, hd, barato=None, nic=None):
    """Total sem e com o HD, um embaixo do outro (o HD é a peça mais cara e pode ficar para depois).
    A NIC Intel é opcional: aparece só somada ao HD mais barato."""
    if hd is None:
        return f"## 💻 Sem HD: {brl(soma)}\n💾 Com HD: — (sem oferta de HD nesta coleta)"
    sem = soma - hd["efetivo"]
    txt = f"## 💻 Sem HD: {brl(sem)}\n"
    if not barato or barato["efetivo"] >= hd["efetivo"]:
        barato = None
    if barato:
        txt += (f"## 💾 Com HD mais barato: {brl(sem + barato['efetivo'])}\n"
                f"-# + {brl(barato['efetivo'])} do HD de {barato['detalhe']}\n")
    if nic:
        h = barato or hd
        marca = "✈️ " if "importado" in nic["flags"] else ""
        txt += (f"## 🔌 HD mais barato + NIC Intel: {brl(sem + h['efetivo'] + nic['efetivo'])}\n"
                f"-# + {marca}{brl(nic['efetivo'])} da NIC (opcional) · [{_md(corta(nic['titulo'], 45))}]({nic['url']})\n")
    txt += (f"## 🗄️ Com HD melhor R$/TB: {brl(soma)}\n"
            f"-# + {brl(hd['efetivo'])} do HD de {hd['detalhe']}")
    return txt


def corta(t, n):
    t = (t or "").strip()
    return t if len(t) <= n else t[:n - 1] + "…"


def avisos(o):
    a = []
    if "usado" in o["flags"]:
        a.append("♻️ usado")
    if "importado" in o["flags"]:
        a.append(f"✈️ anúncio {brl(o['preco'])} + impostos estimados")
    if "variacao_mais_barata" in o["flags"]:
        a.append("⚠️ preço da variação mais barata — conferir")
    return a


def valor_compra(o, unidade):
    """Quanto se paga de fato: o HD inteiro (não o R$/TB) ou o conjunto de 64 GB de RAM."""
    return o["efetivo"] if unidade == "por_tb" else o["valor_un"]


def preco_txt(o, unidade, negrito=True):
    """Preço de compra em destaque; R$/TB ou a conta dos pentes só como detalhe."""
    b = "**" if negrito else ""
    if unidade == "por_tb":
        return f"{b}{brl(o['efetivo'])}{b} · {o['detalhe']} ({brl(o['valor_un'])}/TB)"
    if unidade == "por_gb" and o["detalhe"]:
        gb = int(o["detalhe"].split()[0])
        n = 64 // gb if gb and 64 % gb == 0 else 0
        conta = f"{n}× {brl(o['efetivo'])} de {o['detalhe']}" if n > 1 else f"{brl(o['efetivo'])} · {o['detalhe']}"
        return f"{b}{brl(o['valor_un'])}{b} p/ 64 GB ({conta})"
    return f"{b}{brl(valor_compra(o, unidade))}{b}"


def campo_preco(o, unidade):
    return preco_txt(o, unidade).replace(" (", "\n(", 1)


def menor_visto(con, cid, unidade):
    """Menor já visto (o ranking do HD é por R$/TB); para HD mostra também o preço do HD daquele dia."""
    m = con.execute("SELECT valor_un, ts, item_id FROM minimos WHERE cat=?", (cid,)).fetchone()
    if not m:
        return None, None
    data = f"{m[1][8:10]}/{m[1][5:7]}"
    if unidade == "por_tb":
        o = con.execute("SELECT efetivo, detalhe FROM ofertas WHERE cat=? AND ts=? AND item_id=? LIMIT 1",
                        (cid, m[1], m[2])).fetchone()
        if o:
            return f"{brl(o[0])} · {o[1]} ({brl(m[0])}/TB)", data
        return f"{brl(m[0])}/TB", data
    u = UNID.get(unidade, "")
    return brl(m[0]) + (f" {u}" if u else ""), data


def embed_categoria(con, exec_id, cid, cat):
    u = UNID.get(cat["unidade"], "")
    br = melhores(con, exec_id, cid, 3, True)
    imp = melhores(con, exec_id, cid, 1, False)
    m = menor_visto(con, cid, cat["unidade"])
    e = {"title": corta(f"{ICONE.get(cid, '•')} {cat['nome']}", 250), "fields": []}
    if br:
        b = br[0]
        e["url"] = b["url"]
        e["color"] = COR_LOJA.get(b["loja"], COR_NEUTRA)
        e["description"] = f"[{corta(b['titulo'], 150)}]({b['url']})"
        if b.get("imagem"):
            e["thumbnail"] = {"url": b["imagem"]}
        e["fields"] += [
            {"name": "🇧🇷 Melhor preço", "value": campo_preco(b, cat["unidade"]), "inline": True},
            {"name": "Loja", "value": f"{NOME_LOJA.get(b['loja'], b['loja'])}\n{corta(b['vendedor'], 40)}", "inline": True},
            {"name": "Vendas", "value": str(b["vendas"]), "inline": True},
        ]
        av = avisos(b)
        if av:
            e["fields"].append({"name": "Atenção", "value": "\n".join(av), "inline": False})
        if len(br) > 1:
            outros = "\n".join(f"{preco_txt(o, cat['unidade'], False)} · {NOME_LOJA.get(o['loja'], o['loja'])} · "
                               f"[{corta(o['titulo'], 55)}]({o['url']})" for o in br[1:])
            e["fields"].append({"name": "Também no Brasil", "value": corta(outros, 1000), "inline": False})
    else:
        e["color"] = COR_NEUTRA
        e["description"] = "Nada confiável no Brasil nesta coleta."
    if imp:
        i = imp[0]
        e["fields"].append({"name": "✈️ Importado (estimado c/ impostos)",
                            "value": preco_txt(i, cat["unidade"], False) +
                                     f" · [{corta(i['titulo'], 60)}]({i['url']})\n⚠️ variação mais barata — conferir",
                            "inline": False})
    if m[0]:
        e["footer"] = {"text": f"Menor já visto no Brasil: {m[0]} em {m[1]}"}
    return e


def _md(t):
    """Texto seguro dentro de [..](..) no Discord."""
    return (t or "").replace("[", "(").replace("]", ")").replace("*", "").replace("_", " ").replace("`", "'")


def _bloco_categoria(con, exec_id, cid, cat, curto=False):
    br = melhores(con, exec_id, cid, 3, True)
    imp = melhores(con, exec_id, cid, 1, False)
    m = menor_visto(con, cid, cat["unidade"])
    nome = cat["nome"].split(" (")[0]
    linhas = [f"**{ICONE.get(cid, '•')} {nome}**"]
    if br:
        b = br[0]
        tags = " ♻️ usado" if "usado" in b["flags"] else ""
        n = 40 if curto else 60
        linhas.append(f"🇧🇷 {preco_txt(b, cat['unidade'])} · {NOME_LOJA.get(b['loja'], b['loja'])}{tags}\n"
                      f"└ [{_md(corta(b['titulo'], n))}]({b['url']})")
        tb = (lambda o: f" {o['detalhe']}" if cat["unidade"] == "por_tb" else "")
        alt = [f"[{brl(valor_compra(o, cat['unidade']))}{tb(o)} {NOME_LOJA.get(o['loja'], o['loja'])}]({o['url']})" for o in br[1:]]
        if imp:
            alt.append(f"✈️ [{brl(valor_compra(imp[0], cat['unidade']))} est.]({imp[0]['url']})")
        if alt and not curto:
            linhas.append("└ outras: " + " · ".join(alt))
        if cid == "hdd":
            tam = hd_por_tamanho(con, exec_id)
            if len(tam) > 1:
                linhas.append("└ por tamanho: " + " · ".join(
                    f"[{o['detalhe']} {brl(o['efetivo'])}]({o['url']})" for o in tam[:8 if not curto else 5]))
    else:
        linhas.append("🇧🇷 nada confiável nesta coleta" +
                      (f" · ✈️ [{brl(valor_compra(imp[0], cat['unidade']))} est.]({imp[0]['url']})" if imp else ""))
    if m[0]:
        linhas.append(f"└ menor já visto: {m[0]} ({m[1]})")
    return "\n".join(linhas)


def embeds_resumo(con, exec_id):
    """Uma mensagem só: um embed com todas as peças e os links clicáveis."""
    ex = con.execute("SELECT inicio, brutos, validos, obs FROM execucoes WHERE id=?", (exec_id,)).fetchone()
    soma, partes, faltam, importados, hd = total_servidor(con, exec_id)
    tam = hd_por_tamanho(con, exec_id)
    barato = min(tam, key=lambda o: o["efetivo"]) if tam else None
    topo = (linhas_total(soma, hd, barato, nic_opcional(con, exec_id)) + "\nPeças, sem frete: " + " + ".join(partes)
            + (f"\n✈️ Sem oferta confiável no Brasil, entrou o importado estimado: {', '.join(importados)}" if importados else "")
            + (f"\n⚠️ **Faltou na soma:** {', '.join(faltam)}" if faltam else ""))
    for curto in (False, True):
        blocos = [_bloco_categoria(con, exec_id, cid, cat, curto) for cid, cat in CFG["categorias"].items()]
        desc = topo + "\n\n" + "\n\n".join(blocos)
        if len(desc) <= 4000:
            break
    # 03/12/2026 22h: o resumo quebrou com float('5.6601 sem=mercadolivre') — obs tem mais que o dólar
    usd = dolar_da_obs(ex[3])
    return [{
        "title": "🖥️ Servidor Xeon — resumo de preços",
        "color": COR_CAPA,
        "description": corta(desc, 4096),
        "fields": [
            {"name": "Coleta", "value": f"#{exec_id}", "inline": True},
            {"name": "Anúncios", "value": f"{ex[2]} válidos de {ex[1]}", "inline": True},
            {"name": "Dólar", "value": f"R$ {usd:.2f}".replace(".", ",") if usd else "—", "inline": True},
        ],
        "footer": {"text": "🇧🇷 melhor no Brasil · ✈️ importado com impostos estimados · preços sem frete"},
        "timestamp": ex[0],
    }]


def embed_queda(cid, cat, b, antes, exec_id):
    u = UNID.get(cat["unidade"], "")
    queda = (1 - b["valor_un"] / antes) * 100
    e = {"title": corta(f"📉 Novo menor preço — {cat['nome']}", 250), "url": b["url"], "color": COR_QUEDA,
         "description": f"[{corta(b['titulo'], 200)}]({b['url']})",
         "fields": [
             {"name": "Agora", "value": campo_preco(b, cat["unidade"]), "inline": True},
             {"name": "Antes", "value": f"{brl(antes)}" + ("/TB" if cat["unidade"] == "por_tb" else (f" {u}" if u else "")), "inline": True},
             {"name": "Queda", "value": f"**−{queda:.1f}%**".replace(".", ","), "inline": True},
             {"name": "Loja", "value": f"{NOME_LOJA.get(b['loja'], b['loja'])} · {corta(b['vendedor'], 40)}", "inline": True},
             {"name": "Vendas", "value": str(b["vendas"]), "inline": True},
         ],
         "footer": {"text": f"xeon-watch · coleta #{exec_id}"},
         "timestamp": datetime.now(TZ).isoformat(timespec="seconds")}
    if b.get("imagem"):
        e["thumbnail"] = {"url": b["imagem"]}
    av = avisos(b)
    if av:
        e["fields"].append({"name": "Atenção", "value": "\n".join(av), "inline": False})
    return e


def linha_oferta(o):
    extra = f" · {o['detalhe']}" if o["detalhe"] else ""
    flags = []
    if "usado" in o["flags"]:
        flags.append("usado")
    if "importado" in o["flags"]:
        flags.append(f"importado: {brl(o['preco'])} + impostos estimados")
    if "variacao_mais_barata" in o["flags"]:
        flags.append("conferir variação")
    f = f" ({'; '.join(flags)})" if flags else ""
    return f"{brl(o['efetivo'])}{extra} · {o['loja']} · {o['vendas']} vend.{f}\n  {o['titulo'][:90]}\n  <{o['url']}>"


UNID = {"por_gb": "p/ 64 GB", "por_tb": "por TB"}


def montar_resumo(con, exec_id):
    linhas = [f"**Xeon-watch — {datetime.now(TZ):%d/%m %H:%M}** (Brasil primeiro; importados só como referência)"]
    soma, faltam = 0.0, []
    for cid, cat in CFG["categorias"].items():
        br = melhores(con, exec_id, cid, 2, True)
        imp = melhores(con, exec_id, cid, 1, False)
        linhas.append(f"\n__{cat['nome']}__")
        if br:
            b = br[0]
            linhas.append(f"🇧🇷 {preco_txt(b, cat['unidade'], False)} — " + linha_oferta(b))
            if cid in AVULSAS:
                soma += valor_compra(b, cat["unidade"])
        else:
            linhas.append("🇧🇷 nada confiável nesta coleta")
            if cid in AVULSAS:
                faltam.append(cid)
        if imp:
            i = imp[0]
            linhas.append(f"✈️ {preco_txt(i, cat['unidade'], False)} (estimado c/ impostos) — " + linha_oferta(i))
        m = menor_visto(con, cid, cat["unidade"])
        if m[0]:
            linhas.append(f"menor já visto 🇧🇷: {m[0]} em {m[1]}")
    soma, partes, faltam, importados, hd = total_servidor(con, exec_id)
    falta = f" — FALTOU: {', '.join(faltam)}" if faltam else ""
    imp = f" (✈️ importado estimado: {', '.join(importados)})" if importados else ""
    sem = f"**Sem HD: {brl(soma - hd['efetivo'])}** · " if hd is not None else ""
    tam = hd_por_tamanho(con, exec_id)
    if tam:
        linhas.append("HD por tamanho 🇧🇷: " + " · ".join(f"{o['detalhe']} {brl(o['efetivo'])}" for o in tam))
    linhas.append(f"\n{sem}**Com HD: {brl(soma)}** (sem frete) = " + " + ".join(partes) + imp + falta)
    nic = nic_opcional(con, exec_id)
    if nic and tam:
        h = min(tam, key=lambda o: o["efetivo"])
        linhas.append(f"Opcional: HD mais barato + NIC Intel = {brl(soma - hd['efetivo'] + h['efetivo'] + nic['efetivo'])}"
                      f" (NIC {brl(nic['efetivo'])})")
    return "\n".join(linhas)


# ---------------------------------------------------------------- comandos
API_TIMEOUT_S = 3600  # Shopee com rajada de erros + segunda rodada de 5 min (v1.5.0) pode passar dos 30 min
RETENTAR_S = 1800   # coleta zerada (ex.: DNS fora, 01/12 11h) → tenta de novo uma vez depois disso
AVISOS = os.path.join(BASE, "data", "avisos.json")


def montar_buscas(categorias):
    """Busca → categorias, por loja. Loja do config.json que não existe mais (ex.: "mercadolivre") é ignorada com
    uma linha no log em vez de quebrar quem ainda tem o config antigo."""
    buscas = {loja: {} for loja in LOJAS}
    ignoradas = set()
    for cid, cat in categorias.items():
        for loja, qs in cat["buscas"].items():
            if loja not in buscas:
                ignoradas.add(loja)
                continue
            for q in qs:
                buscas[loja].setdefault(q, []).append(cid)
    if ignoradas:
        log(f"config.json: loja(s) que o xeon-watch não consulta mais, ignorada(s): {', '.join(sorted(ignoradas))}")
    return buscas


def coletar(resumo, enviar):
    buscas = montar_buscas(CFG["categorias"])
    for tentativa in (1, 2):
        inicio = datetime.now(TZ).isoformat(timespec="seconds")
        usd = dolar()
        brutos = buscar_todas(buscas)
        if brutos or tentativa == 2:
            break
        log(f"coleta zerada (nenhuma loja respondeu); tento de novo em {RETENTAR_S // 60} min")
        time.sleep(RETENTAR_S)
    por_loja = {loja: sum(1 for b in brutos if b["loja"] == loja) for loja in buscas if buscas[loja]}
    vazias = [loja for loja, n in por_loja.items() if not n]
    if vazias:
        avisar_vazias(vazias, todas=not brutos, enviar=enviar)
    return gravar_e_avisar(buscas, brutos, inicio, usd, resumo, enviar, vazias)


def vazias_anteriores():
    """Lojas que vieram vazias na coleta anterior (campo obs 'sem=…' da última execução gravada)."""
    try:
        con = abrir_db()
        r = con.execute("SELECT obs FROM execucoes ORDER BY id DESC LIMIT 1").fetchone()
        con.close()
    except sqlite3.Error:
        return set()
    return vazias_da_obs(r[0]) if r else set()


def avisar_vazias(vazias, todas, enviar, anteriores=None):
    """Loja sem nenhuma oferta passava em silêncio (o ML ficou de 23/11 a 02/12 sem trazer nada). Avisa no Discord
    quando a loja vem vazia em DUAS coletas seguidas — a Shopee devolve "System Error" em rajadas quase toda
    manhã e uma coleta vazia sozinha não é problema (04/12/2026) — no máximo 1× por dia para o mesmo conjunto de
    lojas. Coleta toda zerada avisa sempre."""
    hoje = datetime.now(TZ).date().isoformat()
    if anteriores is None:
        anteriores = vazias_anteriores()
    linhas = [f"• {NOME_LOJA.get(l, l)}: {MOTIVO_VAZIA.get(l, 'nenhuma oferta (veja /var/log/xeon-watch.log)')}" for l in vazias]
    log("lojas sem ofertas: " + "; ".join(linhas).replace("• ", ""))
    if not todas:
        repetidas = [l for l in vazias if l in anteriores]
        if not repetidas:
            log("vazia só nesta coleta; aviso no Discord se vier vazia de novo na próxima")
            return
        vazias = repetidas
        linhas = [f"• {NOME_LOJA.get(l, l)}: {MOTIVO_VAZIA.get(l, 'nenhuma oferta nas 2 últimas coletas (veja /var/log/xeon-watch.log)')}"
                  for l in vazias]
    chave = ",".join(sorted(vazias))
    try:
        est = json.load(open(AVISOS))
    except (OSError, ValueError):
        est = {}
    if not enviar or (not todas and est.get(chave) == hoje):
        return
    titulo = ("⚠️ **xeon-watch**: a coleta veio **zerada** mesmo depois de tentar de novo."
              if todas else "⚠️ **xeon-watch**: loja sem nenhuma oferta em duas coletas seguidas (os preços dela não entram no resumo):")
    discord(texto=titulo + "\n" + "\n".join(linhas))
    est = {k: v for k, v in est.items() if v == hoje}
    est[chave] = hoje
    tmp = AVISOS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(est, f)
    os.replace(tmp, AVISOS)


def buscar_kabum(buscas_kabum):
    brutos = []
    for slug in buscas_kabum:
        sock = any(CFG["categorias"][c].get("socket_na_descricao") for c in buscas_kabum[slug])
        try:
            brutos += kabum(slug, sock)
        except Exception as e:
            log(f"[kabum] erro em '{slug}': {e}")
        time.sleep(4)
    return brutos


def buscar_todas(buscas):
    """As três lojas ao mesmo tempo (APIs e sites diferentes, cada uma com o próprio ritmo) — v1.5.0, 14/12/2026:
    antes a AliExpress e a KaBuM esperavam a Shopee terminar (~1,5 min a mais por coleta). A ordem dos resultados
    continua Shopee → AliExpress → KaBuM. Erro inesperado numa loja não derruba as outras."""
    tarefas = [("shopee", lambda: rodar_api("shopee_collector", "fetch_shopee.py", list(buscas["shopee"]))),
               ("aliexpress", lambda: rodar_api("aliexpress_collector", "fetch_ali.py", list(buscas["aliexpress"]))),
               ("kabum", lambda: buscar_kabum(buscas["kabum"]))]
    brutos = []
    with ThreadPoolExecutor(max_workers=len(tarefas)) as ex:
        futuros = [(loja, ex.submit(f)) for loja, f in tarefas]
        for loja, fut in futuros:
            try:
                brutos += fut.result()
            except Exception as e:
                log(f"[{loja}] erro inesperado: {e}")
    return brutos


def gravar_e_avisar(buscas, brutos, inicio, usd, resumo, enviar, vazias):
    ofertas, vistos = [], set()
    for it in brutos:
        for cid in buscas[it["loja"]].get(it["busca"], []):
            chave = (cid, it["loja"], it["id"])
            if chave in vistos:
                continue
            o = classificar(cid, CFG["categorias"][cid], it, usd)
            if o:
                vistos.add(chave)
                ofertas.append(o)

    con = abrir_db()
    cur = con.execute("INSERT INTO execucoes(inicio, brutos, validos, obs) VALUES (?,?,?,?)",
                      (inicio, len(brutos), len(ofertas), f"usd={usd:.4f}" + (f" sem={','.join(vazias)}" if vazias else "")))
    eid = cur.lastrowid
    con.executemany("""INSERT INTO ofertas(exec_id, ts, cat, loja, item_id, titulo, preco, preco_max,
        efetivo, valor_un, detalhe, flags, vendas, nota, vendedor, url, imagem)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", [
        (eid, inicio, o["cat"], o["loja"], o["id"], o["titulo"], o["preco"], o.get("preco_max"),
         o["efetivo"], o["valor_un"], o["detalhe"], o["flags"], o["vendas"], str(o.get("nota")),
         o["vendedor"], o["url"], o.get("imagem") or "") for o in ofertas])

    alertas = []
    for cid, cat in CFG["categorias"].items():
        br = melhores(con, eid, cid, 1, True)
        if not br:
            continue
        b = br[0]
        ant = con.execute("SELECT valor_un FROM minimos WHERE cat=?", (cid,)).fetchone()
        if ant is None or b["valor_un"] < ant[0]:
            con.execute("INSERT OR REPLACE INTO minimos VALUES (?,?,?,?,?,?)",
                        (cid, b["valor_un"], inicio, b["loja"], b["item_id"], b["titulo"]))
        if ant is not None and b["valor_un"] < ant[0] * (1 - CFG["alerta_queda_minima"]):
            alertas.append(embed_queda(cid, cat, b, ant[0], eid))
    con.execute("UPDATE execucoes SET fim=? WHERE id=?", (datetime.now(TZ).isoformat(timespec="seconds"), eid))
    con.commit()

    por_cat = {}
    for o in ofertas:
        por_cat[o["cat"]] = por_cat.get(o["cat"], 0) + 1
    log(f"execução {eid}: {len(brutos)} brutos, {len(ofertas)} válidos {por_cat}, dólar {usd:.2f}")
    if alertas:
        log(f"{len(alertas)} queda(s) de preço")
        if enviar:
            discord(embeds=alertas)
    if resumo:
        print(montar_resumo(con, eid))
        if enviar:
            discord(embeds=embeds_resumo(con, eid))
    return 0 if ofertas else 1


def relatorio(enviar):
    con = abrir_db()
    r = con.execute("SELECT max(id) FROM execucoes").fetchone()
    if not r or not r[0]:
        print("sem coletas ainda")
        return 1
    print(montar_resumo(con, r[0]))
    if enviar:
        discord(embeds=embeds_resumo(con, r[0]))
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in ("coletar", "relatorio"):
        print(__doc__)
        sys.exit(2)
    if a[0] == "coletar":
        sys.exit(coletar("--resumo" in a, "--sem-discord" not in a))
    sys.exit(relatorio("--discord" in a))

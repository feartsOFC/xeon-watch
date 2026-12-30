"""Testes do xeon-watch sem rede, sem Discord e sem a plataforma.

    python3 -m unittest discover -s tests -t .

Cobrem o que já deu problema: coleta zerada por falta de DNS (01/12/2026), aviso repetido no Discord, o resumo das
22h quebrando com o campo obs 'usd=… sem=…' (03/12/2026), aviso de loja vazia por uma falha passageira da Shopee
(04/12/2026), a Shopee inteira de fora por uma rajada no começo (14/12/2026), a saída do Mercado Livre (04/12/2026), a leitura de capacidade dos títulos, a NIC opcional
(08/12/2026), o imposto estimado da AliExpress e o aviso de queda de preço.
"""
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def carregar():
    spec = importlib.util.spec_from_file_location("watch_teste", os.path.join(RAIZ, "watch.py"))
    m = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "argv", ["teste"]):
        spec.loader.exec_module(m)
    m.log = lambda msg: None
    m.time = mock.Mock(sleep=lambda s: None, time=__import__("time").time)
    return m


W = carregar()


class BancoTemp(unittest.TestCase):
    """Banco e estado de avisos numa pasta temporária; o Discord vira uma lista."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xeon-teste-")
        self.enviados = []
        self.p = [mock.patch.object(W, "DB", os.path.join(self.tmp, "precos.db")),
                  mock.patch.object(W, "AVISOS", os.path.join(self.tmp, "avisos.json")),
                  mock.patch.object(W, "discord", lambda texto=None, embeds=None: self.enviados.append(texto or embeds))]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def execucao(self, obs, ofertas=()):
        con = W.abrir_db()
        eid = con.execute("INSERT INTO execucoes(inicio, brutos, validos, obs) VALUES (?,?,?,?)",
                          ("2026-12-03T22:00:00-03:00", len(ofertas), len(ofertas), obs)).lastrowid
        for cat, loja, valor, flags in ofertas:
            con.execute("""INSERT INTO ofertas(exec_id, ts, cat, loja, item_id, titulo, preco, efetivo, valor_un, detalhe,
                flags, vendas, nota, vendedor, url, imagem) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (eid, "2026-12-03T22:00:00-03:00", cat, loja, f"{loja}-{cat}-{valor}", f"{cat} teste", valor,
                         valor, valor, "", flags, 0, "None", "vendedor", "https://exemplo/x", ""))
        con.commit()
        return con, eid


class TestAvisos(BancoTemp):
    def test_vazia_numa_coleta_so_nao_avisa(self):
        # 04/12/2026 11h: a Shopee deu "System Error" e veio vazia uma vez → não é motivo para aviso
        W.avisar_vazias(["shopee"], todas=False, enviar=True, anteriores=set())
        self.assertEqual(self.enviados, [])

    def test_vazia_em_duas_coletas_seguidas_avisa(self):
        W.avisar_vazias(["shopee"], todas=False, enviar=True, anteriores={"shopee"})
        self.assertEqual(len(self.enviados), 1)
        self.assertIn("Shopee", self.enviados[0])
        self.assertIn("duas coletas seguidas", self.enviados[0])

    def test_so_avisa_as_que_repetiram(self):
        W.avisar_vazias(["shopee", "kabum"], todas=False, enviar=True, anteriores={"kabum"})
        self.assertEqual(len(self.enviados), 1)
        self.assertIn("KaBuM", self.enviados[0])
        self.assertNotIn("Shopee", self.enviados[0])

    def test_anteriores_vem_do_banco(self):
        con, _ = self.execucao("usd=5.6601 sem=shopee")
        con.close()
        self.assertEqual(W.vazias_anteriores(), {"shopee"})
        W.avisar_vazias(["shopee"], todas=False, enviar=True)
        self.assertEqual(len(self.enviados), 1)

    def test_banco_vazio_nao_avisa_nem_quebra(self):
        self.assertEqual(W.vazias_anteriores(), set())
        W.avisar_vazias(["shopee"], todas=False, enviar=True)
        self.assertEqual(self.enviados, [])

    def test_loja_vazia_avisa_uma_vez_por_dia(self):
        W.avisar_vazias(["kabum"], todas=False, enviar=True, anteriores={"kabum"})
        W.avisar_vazias(["kabum"], todas=False, enviar=True, anteriores={"kabum"})
        self.assertEqual(len(self.enviados), 1)
        W.avisar_vazias(["kabum", "shopee"], todas=False, enviar=True, anteriores={"kabum", "shopee"})  # conjunto novo
        self.assertEqual(len(self.enviados), 2)

    def test_coleta_zerada_avisa_sempre(self):
        W.avisar_vazias(["shopee"], todas=True, enviar=True, anteriores=set())
        W.avisar_vazias(["shopee"], todas=True, enviar=True, anteriores=set())
        self.assertEqual(len(self.enviados), 2)
        self.assertIn("zerada", self.enviados[0])

    def test_sem_enviar_nao_manda(self):
        W.avisar_vazias(["shopee"], todas=True, enviar=False, anteriores=set())
        self.assertEqual(self.enviados, [])

    def test_estado_corrompido_nao_quebra(self):
        with open(W.AVISOS, "w") as f:
            f.write("{quebrado")
        W.avisar_vazias(["shopee"], todas=False, enviar=True, anteriores={"shopee"})
        self.assertEqual(len(self.enviados), 1)
        json.load(open(W.AVISOS))


class TestResumo(BancoTemp):
    """03/12/2026 22h: ValueError: could not convert string to float: '5.6601 sem=mercadolivre' — o resumo do dia
    não saiu. Qualquer obs gravado por gravar_e_avisar() tem que passar por embeds_resumo()."""

    def test_obs(self):
        casos = {"usd=5.6601": (5.6601, set()), "usd=5.6601 sem=shopee": (5.6601, {"shopee"}),
                 "usd=5.6601 sem=shopee,kabum": (5.6601, {"shopee", "kabum"}), "": (None, set()), None: (None, set())}
        for obs, (usd, sem) in casos.items():
            with self.subTest(obs=obs):
                self.assertEqual(W.dolar_da_obs(obs), usd)
                self.assertEqual(W.vazias_da_obs(obs), sem)

    def test_embed_com_loja_vazia_no_obs(self):
        con, eid = self.execucao("usd=5.6601 sem=shopee", [("cpu", "kabum", 99.0, "")])
        e = W.embeds_resumo(con, eid)[0]
        dolar = next(f["value"] for f in e["fields"] if f["name"] == "Dólar")
        self.assertEqual(dolar, "R$ 5,66")

    def test_embed_sem_dolar(self):
        con, eid = self.execucao(None)
        e = W.embeds_resumo(con, eid)[0]
        self.assertEqual(next(f["value"] for f in e["fields"] if f["name"] == "Dólar"), "—")

    def test_gravar_com_loja_vazia_e_resumo_nao_quebra(self):
        # o caminho real do cron das 22h: grava o obs com "sem=" e monta o resumo em seguida
        buscas = W.montar_buscas(W.CFG["categorias"])
        with mock.patch("builtins.print"):
            W.gravar_e_avisar(buscas, [], "2026-12-03T22:00:00-03:00", 5.6601, True, True, ["shopee", "kabum"])
        self.assertEqual(len(self.enviados), 1)
        obs = W.abrir_db().execute("SELECT obs FROM execucoes").fetchone()[0]
        self.assertEqual(W.vazias_da_obs(obs), {"shopee", "kabum"})


class TestLojaQueSaiu(BancoTemp):
    """04/12/2026: o Mercado Livre saiu (API 403 ResourceDeprecated desde 23/11)."""

    def test_config_sem_mercado_livre(self):
        self.assertNotIn("mercadolivre", W.CFG)
        for cid, cat in W.CFG["categorias"].items():
            with self.subTest(cat=cid):
                self.assertNotIn("mercadolivre", cat["buscas"])
        self.assertNotIn("mercadolivre", W.LOJAS)

    def test_config_antigo_com_loja_que_saiu_nao_quebra(self):
        cats = {"cpu": {"buscas": {"kabum": ["xeon"], "mercadolivre": ["xeon e5"]}}}
        b = W.montar_buscas(cats)
        self.assertEqual(set(b), set(W.LOJAS))
        self.assertEqual(b["kabum"], {"xeon": ["cpu"]})

    def test_buscar_todas_consulta_todas_as_lojas(self):
        chamadas = []
        buscas = {"shopee": {"a": ["cpu"]}, "aliexpress": {"b": ["cpu"]}, "kabum": {"c": ["cpu"]}}
        with mock.patch.object(W, "rodar_api", lambda img, f, qs: chamadas.append(img) or []), \
                mock.patch.object(W, "kabum", lambda slug, sock: chamadas.append("kabum") or []):
            W.buscar_todas(buscas)
        self.assertEqual(sorted(chamadas), sorted(["shopee_collector", "aliexpress_collector", "kabum"]))
        self.assertEqual(set(buscas), set(W.LOJAS))

    def test_minimo_de_loja_que_saiu_e_refeito(self):
        con, _ = self.execucao("usd=5.6", [("placa", "mercadolivre", 589.0, ""), ("placa", "shopee", 700.0, ""),
                                            ("placa", "kabum", 650.0, ""), ("placa", "aliexpress", 400.0, "importado"),
                                            ("cooler", "mercadolivre", 199.0, "")])
        con.execute("INSERT INTO minimos VALUES ('placa', 589, '2026-12-01T00:00:00-03:00', 'mercadolivre', 'MLB1', 'p')")
        con.execute("INSERT INTO minimos VALUES ('cooler', 199, '2026-12-01T00:00:00-03:00', 'mercadolivre', 'MLB2', 'c')")
        # oferta mais barata, mas de antes do mínimo do ML (regras antigas da categoria): não entra
        con.execute("""INSERT INTO ofertas(exec_id, ts, cat, loja, item_id, titulo, valor_un, flags)
            VALUES (0, '2026-11-09T19:00:00-03:00', 'placa', 'shopee', 'velha', 'placa antiga', 100, '')""")
        con.execute("INSERT INTO minimos VALUES ('cpu', 71, 'x', 'shopee', 'S1', 'cpu')")
        con.commit()
        con.close()
        con = W.abrir_db()
        m = {r[0]: (r[1], r[2]) for r in con.execute("SELECT cat, valor_un, loja FROM minimos")}
        self.assertEqual(m["placa"], (650.0, "kabum"))        # importado não conta como 🇧🇷
        self.assertNotIn("cooler", m)                         # só havia do ML
        self.assertEqual(m["cpu"], (71.0, "shopee"))          # loja que ficou não muda


class TestColeta(unittest.TestCase):
    def test_zerada_tenta_de_novo(self):
        chamadas, dormiu = [], []
        respostas = [[], [{"loja": "shopee"}]]
        with mock.patch.object(W, "buscar_todas", lambda b: chamadas.append(1) or respostas.pop(0)), \
                mock.patch.object(W, "dolar", lambda: 5.0), \
                mock.patch.object(W, "avisar_vazias", lambda *a, **k: None), \
                mock.patch.object(W, "gravar_e_avisar", lambda *a: "ok"), \
                mock.patch.object(W.time, "sleep", lambda s: dormiu.append(s)):
            self.assertEqual(W.coletar(resumo=False, enviar=False), "ok")
        self.assertEqual(len(chamadas), 2)
        self.assertEqual(dormiu, [W.RETENTAR_S])

    def test_com_ofertas_nao_repete(self):
        chamadas = []
        with mock.patch.object(W, "buscar_todas", lambda b: chamadas.append(1) or [{"loja": "shopee"}]), \
                mock.patch.object(W, "dolar", lambda: 5.0), \
                mock.patch.object(W, "avisar_vazias", lambda *a, **k: None), \
                mock.patch.object(W, "gravar_e_avisar", lambda *a: "ok"):
            W.coletar(resumo=False, enviar=False)
        self.assertEqual(len(chamadas), 1)


class TestTitulos(unittest.TestCase):
    def test_capacidade_ram(self):
        casos = {"memoria ddr4 4x16gb ecc": 64, "kit 2 x 32 gb": 64, "16gb ddr4 2400": 16,
                 "kit com 4 pentes 16gb": 64, "ddr4 4x 12gb": None, "sem capacidade": None}
        for t, esperado in casos.items():
            with self.subTest(t=t):
                self.assertEqual(W.capacidade_ram(t), esperado)

    def test_capacidade_hd(self):
        for t, esperado in {"hd 8tb nas": 8, "ironwolf 20 tb": 20, "hd 500 tb": None, "ssd 480gb": None}.items():
            with self.subTest(t=t):
                self.assertEqual(W.capacidade_hd(t), esperado)


class TestNic(BancoTemp):
    """NIC Intel opcional (08/12/2026): só chips 1 GbE de driver igb, fora do total do servidor."""

    def classifica(self, titulo, loja="shopee"):
        item = {"titulo": titulo, "preco": 150.0, "loja": loja, "id": "1"}
        return W.classificar("nic", W.CFG["categorias"]["nic"], item, 5.5)

    def test_titulos(self):
        aceita = ["Placa de Rede Intel I350-T2 Dual Gigabit PCIe", "Intel i210-T1 Gigabit Network Adapter",
                  "Placa de rede Intel I350-T4 4 portas servidor usada",
                  # títulos reais da Shopee em 08/12/2026
                  "Placa De Rede Ethernet Dell V5XVT Intel I350-T2 DP 1GB PCIe YG4N3 7MJH5 8WWC9",
                  "Dell 0T34F4 0K9CR1 0NWK2 Intel I350-T4 Placa Adaptadora De Rede De Servidor Ethernet",
                  "Placa De Rede De Altura Total INTEL HP I210-T1 De Porta Única 1 Gb RJ-45 728562-001",
                  "Usado para placa de interface de rede Gigabit de porta única Intel I210-T1 728562-001"]
        recusa = ["Placa de rede Intel I226-V 2.5G PCIe", "Intel X540-T2 10G", "Intel I350 SFP fibra",
                  "Adaptador USB Ethernet Intel I210", "Mini PC firewall 4x Intel I226",
                  "Placa de rede Realtek RTL8111H PCIe",
                  # coleta 63 (08/12/2026): espelhos e suportes passavam como NIC
                  "Blende de placa traseira I/O IO Shield para placa de rede Gigabit de porta única Intel I210",
                  "Suporte de proteção para conector de E/S W IO para Intel I210 T1",
                  "Io i/o escudo suporte em branco para intel i210 t1",
                  "Placa de Bloqueio/Viseira (Bezel Baffle) para Placa de Rede Intel I210 T1",
                  "IBM Intel I350-T4 ML2 Placa Adaptadora Ethernet De 4 Portas",
                  "Intel I350AM2 para I350-T2 OCP3.0 Adaptador de rede Ethernet RJ45",
                  "Placa Filha De Rede Dell Intel X540/I350 2x 10GbE 1GbE RJ-45"]
        for t in aceita:
            with self.subTest(t=t):
                self.assertIsNotNone(self.classifica(t))
        for t in recusa:
            with self.subTest(t=t):
                self.assertIsNone(self.classifica(t))

    def test_fora_do_total(self):
        self.assertNotIn("nic", W.PECAS_TOTAL)
        self.assertNotIn("nic", W.AVULSAS)

    def test_ssd_sem_exigir_dram(self):
        """29/12/2026: SSD de ~512 GB de volta, sem exigir DRAM, com id novo (o mínimo antigo era de SSD com DRAM)."""
        self.assertNotIn("ssd", W.CFG["categorias"])
        self.assertIn("ssd512", W.PECAS_TOTAL)
        c = lambda t: W.classificar("ssd512", W.CFG["categorias"]["ssd512"], {"titulo": t, "preco": 500.0, "loja": "kabum", "id": "1"}, 5.5)
        for t in ("SSD Kingston 480GB A400, SATA, Leitura 500MB/s e Gravação 450MB/s - SA400S37/480G",
                  "SSD 480GB Patriot Burst Elite, Sata Iii 6GB/s, Leitura 450MB/s"):
            with self.subTest(aceita=t):
                self.assertIsNotNone(c(t))
        for t in ("SSD 480GB Sata 3 Mv480GB 520mb/s", "SSD Externo Kingston 512GB", "SSD Kingston 512GB M.2 2242 NVMe",
                  "SSD Kingston A400 240GB 480GB 960GB", "SSD Kingston 1TB NV3 NVMe"):
            with self.subTest(recusa=t):
                self.assertIsNone(c(t))

    def test_linha_hd_mais_barato_mais_nic(self):
        hd = {"efetivo": 1500.0, "detalhe": "16 TB"}
        barato = {"efetivo": 600.0, "detalhe": "4 TB"}
        nic = {"efetivo": 120.0, "flags": "", "titulo": "Intel I350-T2", "url": "https://exemplo/nic"}
        txt = W.linhas_total(4500.0, hd, barato, nic)
        self.assertIn("HD mais barato + NIC Intel: " + W.brl(3000 + 600 + 120), txt)
        self.assertIn("Com HD melhor R$/TB: " + W.brl(4500), txt)
        # sem HD mais barato que o melhor R$/TB, a NIC soma no próprio HD
        self.assertIn(W.brl(3000 + 1500 + 120), W.linhas_total(4500.0, hd, None, nic))
        self.assertNotIn("NIC", W.linhas_total(4500.0, hd, barato, None))

    def test_resumo_com_e_sem_nic(self):
        con, eid = self.execucao("usd=5.5", [("nic", "shopee", 130.0, "")])
        self.assertEqual(W.nic_opcional(con, eid)["efetivo"], 130.0)
        W.embeds_resumo(con, eid)
        W.montar_resumo(con, eid)
        con2, eid2 = self.execucao("usd=5.5")
        self.assertIsNone(W.nic_opcional(con2, eid2))
        W.embeds_resumo(con2, eid2)


class TestFonteGabinete(BancoTemp):
    """Fonte e gabinete no total do servidor e ventilador de VRM que passava por placa-mãe (29/12/2026)."""

    def classifica(self, cat, titulo):
        return W.classificar(cat, W.CFG["categorias"][cat], {"titulo": titulo, "preco": 300.0, "loja": "kabum", "id": "1"}, 5.5)

    def confere(self, cat, aceita, recusa):
        for t in aceita:
            with self.subTest(aceita=t):
                self.assertIsNotNone(self.classifica(cat, t))
        for t in recusa:
            with self.subTest(recusa=t):
                self.assertIsNone(self.classifica(cat, t))

    def test_fonte(self):
        self.confere("fonte", [
            "Fonte Msi Mag A550bnl 550w 80 Plus Bronze Pfc Ativo C/ Cabo - Preto",
            "Fonte Corsair CX Series CX650, 650W, 80 Plus Bronze, Com Cabo, Preto - CP-9020278-BR",
            "Fonte Cooler Master Mwe V3 Gold 650w Atx 3.1 80 Plus Mpe-6502-acaag-3bbr"], [
            "Fonte Atx De Alimentação Para Pc Bpc/5530smt 550w Cor Preto",            # genérica
            "Fonte MSI MAG A600DN, 600W, 80 Plus White, PFC Ativo, Com Cabo, Preto",   # abaixo de Bronze
            "Fonte Corsair Cx550 550w 80 Plus Bronze usada",
            "Fonte Corsair RM850e, 850W, Cybenetics Gold, Preto",
            "Placa Mãe MSI A520M-A PRO + 5 5500F + Memória XPG 8GB + Fonte 550W Bronze"])

    def test_gabinete(self):
        b = " [baia 3,5 na descricao]"
        self.confere("gabinete", [
            "Gabinete Gamer K-mex Mesh Cg-02c5, 3x Fans RGB, Usb 3.0, Atx, Preto" + b + " [cooler ate 160mm na descricao]",
            "Gabinete Gamer Hayom, Mid Tower, ATX, Matx, Mini-itx, 3 Fans RGB, Mesh Frontal" + b], [
            "Gabinete Gamer K-mex Mesh Cg-02c5, 3x Fans RGB, Atx, Preto",               # sem baia confirmada
            "Gabinete Gamer Liketec Quest, Mid-Tower, M-ATX, 3x Fans, Preto" + b,
            "Gabinete Office, Mini Tower, Micro-ATX e Mini-ITX, 2 Fans" + b,
            "Gabinete Gamer Rise Mode X1, Mid Tower, ATX, Sem FANs, Preto" + b,
            "Gabinete Gamer Liketec Matrix V2, ATX, 3 Ventoinhas" + b + " [cooler ate 150mm na descricao]"])

    def test_marcas_da_descricao(self):
        m = W.marcas_descricao("altura máxima do cooler de cpu: 160 mm. 1 x ssd 2,5” + 1 x hdd 3,5” ou 2 x hdd 3,5”")
        self.assertIn("[baia 3,5 na descricao]", m)
        self.assertIn("[cooler ate 160mm na descricao]", m)
        self.assertIn("150mm", W.marcas_descricao("suporta CPU coolers de até 150mm"))
        self.assertIn("159mm", W.marcas_descricao("Altura Máxima do Air Cooler (Processador): Até 159 mm • 2x Baias para HDD de 3.5\""))
        self.assertEqual(W.marcas_descricao("USB 3.0 e conexão de 3,5 mm para fone"), "")

    def test_ventilador_nao_e_placa(self):
        self.confere("placa", ["Placa-mãe MACHINIST X99 MR9A PRO MAX LGA2011-3 Xeon E5 V3 V4 DDR4 ATX"], [
            "Ventilador MACHINIST VRM adequado para MR9A PRO MAX/MR9S/MR9D PLUS Série X99 Placa-mãe Cooler MOS Fan"])

    def test_entram_no_total(self):
        con, eid = self.execucao("usd=5.5", [("fonte", "kabum", 330.0, ""), ("gabinete", "kabum", 160.0, "")])
        soma, partes, faltam, _, _ = W.total_servidor(con, eid)
        self.assertEqual(soma, 490.0)
        self.assertNotIn("fonte", faltam)
        self.assertNotIn("gabinete", faltam)


class TestImposto(unittest.TestCase):
    """Remessa Conforme estimada (config "importacao": II 20% até US$ 50, 60% − US$ 20 acima, ICMS 20% por dentro).
    Os números esperados foram calculados à mão; se o config mudar, o teste avisa."""

    def setUp(self):
        self.assertEqual(W.CFG["importacao"], {**W.CFG["importacao"], "icms": 0.2, "ii_ate_50_usd": 0.2,
                                               "ii_acima_50_usd": 0.6, "deducao_usd_acima_50": 20})

    def test_ate_50_dolares(self):
        self.assertAlmostEqual(W.custo_importado(100.0, 5.0), 150.0)    # US$ 20: (100 + 20) / 0,8

    def test_exatamente_50_dolares_e_faixa_de_baixo(self):
        self.assertAlmostEqual(W.custo_importado(250.0, 5.0), 375.0)    # (250 + 50) / 0,8

    def test_acima_de_50_dolares(self):
        self.assertAlmostEqual(W.custo_importado(255.0, 5.0), 385.0)    # (255 + 153 − 100) / 0,8
        self.assertAlmostEqual(W.custo_importado(500.0, 5.0), 875.0)    # (500 + 300 − 100) / 0,8

    def test_dolar_muda_a_faixa(self):
        # o mesmo R$ 280 é US$ 56 com dólar a 5 (faixa de 60%) e US$ 46,7 com dólar a 6 (faixa de 20%)
        self.assertAlmostEqual(W.custo_importado(280.0, 5.0), (280 + 168 - 100) / 0.8)
        self.assertAlmostEqual(W.custo_importado(280.0, 6.0), (280 + 56) / 0.8)

    def test_nunca_menor_que_o_preco(self):
        for preco in (1.0, 50.0, 260.0, 1000.0, 5000.0):
            with self.subTest(preco=preco):
                self.assertGreater(W.custo_importado(preco, 5.5), preco)

    def test_classificar_aliexpress_usa_o_imposto(self):
        cat = {"incluir": ["xeon"], "unidade": "cpu"}
        o = W.classificar("cpu", cat, {"titulo": "Xeon E5 2680 v4", "preco": 100.0, "loja": "aliexpress", "id": "1"}, 5.0)
        self.assertEqual(o["efetivo"], 150.0)
        self.assertIn("importado", o["flags"])
        self.assertIn("variacao_mais_barata", o["flags"])
        self.assertFalse(W.confiavel(o))

    def test_classificar_nacional_sem_imposto_e_faixa_de_precos(self):
        cat = {"incluir": ["xeon"], "unidade": "cpu"}
        item = {"titulo": "Xeon E5 2680 v4", "preco": 100.0, "loja": "shopee", "id": "1"}
        o = W.classificar("cpu", cat, item, 5.0)
        self.assertEqual(o["efetivo"], 100.0)
        self.assertTrue(W.confiavel(o))
        self.assertFalse(W.confiavel(W.classificar("cpu", cat, dict(item, preco_max=150.0), 5.0)))   # faixa → fora do 🇧🇷
        self.assertTrue(W.confiavel(W.classificar("cpu", cat, dict(item, preco_max=101.0), 5.0)))    # até 2% é o mesmo preço


class TestQueda(BancoTemp):
    """Aviso "📉 Novo menor preço": só ofertas 🇧🇷, só queda acima de alerta_queda_minima (3%) sobre o menor já visto."""

    CAT = {"cpu": {"nome": "Xeon E5-2680 v4", "unidade": "cpu", "incluir": ["xeon"], "buscas": {"shopee": ["xeon"]}}}

    def setUp(self):
        super().setUp()
        cfg = dict(W.CFG, categorias=self.CAT, alerta_queda_minima=0.03)
        self.p2 = mock.patch.object(W, "CFG", cfg)
        self.p2.start()
        self.n = 0

    def tearDown(self):
        self.p2.stop()
        super().tearDown()

    def coleta(self, *ofertas, enviar=True):
        """ofertas = (loja, preço); grava uma coleta pelo caminho real (gravar_e_avisar) e devolve os embeds de queda."""
        self.n += 1
        brutos = [{"titulo": "Xeon E5 2680 v4", "preco": p, "loja": loja, "id": f"{loja}{self.n}{i}", "busca": "xeon",
                   "vendas": 1, "vendedor": "v", "url": "https://exemplo/x"} for i, (loja, p) in enumerate(ofertas)]
        buscas = {"shopee": {"xeon": ["cpu"]}, "aliexpress": {"xeon": ["cpu"]}, "kabum": {}}
        antes = len(self.enviados)
        W.gravar_e_avisar(buscas, brutos, f"2026-12-08T{10 + self.n:02d}:00:00-03:00", 5.0, False, enviar, [])
        return [e for envio in self.enviados[antes:] for e in envio]

    def minimo(self):
        return W.abrir_db().execute("SELECT valor_un, loja FROM minimos WHERE cat='cpu'").fetchone()

    def test_primeira_coleta_grava_minimo_sem_avisar(self):
        self.assertEqual(self.coleta(("shopee", 100.0)), [])
        self.assertEqual(self.minimo(), (100.0, "shopee"))

    def test_queda_acima_de_3_porcento_avisa(self):
        self.coleta(("shopee", 100.0))
        alertas = self.coleta(("shopee", 95.0))
        self.assertEqual(len(alertas), 1)
        self.assertIn("Novo menor preço", alertas[0]["title"])
        campos = {f["name"]: f["value"] for f in alertas[0]["fields"]}
        self.assertEqual(campos["Queda"], "**−5,0%**")
        self.assertIn(W.brl(100.0), campos["Antes"])
        self.assertEqual(self.minimo()[0], 95.0)

    def test_queda_pequena_atualiza_minimo_sem_avisar(self):
        self.coleta(("shopee", 100.0))
        self.assertEqual(self.coleta(("shopee", 98.0)), [])   # −2%
        self.assertEqual(self.minimo()[0], 98.0)
        # o próximo aviso compara com o mínimo novo (98), não com o antigo (100)
        self.assertEqual(self.coleta(("shopee", 96.0)), [])   # −2,04% sobre 98
        self.assertEqual(len(self.coleta(("shopee", 92.0))), 1)

    def test_preco_subindo_nao_mexe_no_minimo(self):
        self.coleta(("shopee", 100.0))
        self.assertEqual(self.coleta(("shopee", 130.0)), [])
        self.assertEqual(self.minimo()[0], 100.0)

    def test_importado_mais_barato_nao_avisa_nem_vira_minimo(self):
        self.coleta(("shopee", 100.0))
        self.assertEqual(self.coleta(("shopee", 100.0), ("aliexpress", 20.0)), [])   # ✈️ R$ 30 c/ imposto
        self.assertEqual(self.minimo(), (100.0, "shopee"))

    def test_sem_enviar_grava_mas_nao_manda(self):
        self.coleta(("shopee", 100.0))
        self.assertEqual(self.coleta(("shopee", 80.0), enviar=False), [])
        self.assertEqual(self.minimo()[0], 80.0)


class TestConfig(unittest.TestCase):
    def test_categorias_validas(self):
        lojas = set(W.LOJAS)
        for cid, cat in W.CFG["categorias"].items():
            with self.subTest(cat=cid):
                self.assertTrue(set(cat["buscas"]) <= lojas, f"loja desconhecida: {set(cat['buscas']) - lojas}")
                self.assertTrue(any(cat["buscas"].values()), "categoria sem nenhuma busca")


if __name__ == "__main__":
    unittest.main()


def carregar_fetch_shopee():
    spec = importlib.util.spec_from_file_location("fetch_shopee_teste", os.path.join(RAIZ, "fetch_shopee.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)   # sem client/saapi: a parte que fala com a API só roda como __main__
    return m


FS = carregar_fetch_shopee()


class TestShopeeSegundaRodada(unittest.TestCase):
    """v1.5.0 (14/12/2026): às 11h as 3 primeiras buscas falhavam e a Shopee inteira ficava de fora."""

    def rodar(self, falhas_por_busca, queries):
        import io
        tentativas, saida, dormiu, err = {}, [], [], io.StringIO()

        def buscar(q):
            tentativas[q] = tentativas.get(q, 0) + 1
            if tentativas[q] <= falhas_por_busca.get(q, 0):
                raise BaseException("error [10000]: System Error")   # SaAPIError herda de BaseException
            return [{"itemId": 1, "productName": q, "priceMin": "10"}]

        pend = FS.coletar(buscar, queries, dormir=dormiu.append, emitir=lambda l, flush=False: saida.append(json.loads(l)),
                          err=err)
        return pend, [o["busca"] for o in saida], dormiu, tentativas, err.getvalue()

    def test_tudo_certo_sem_segunda_rodada(self):
        pend, ok, dormiu, _, _ = self.rodar({}, ["a", "b"])
        self.assertEqual((pend, ok), ([], ["a", "b"]))
        self.assertNotIn(FS.SEGUNDA_RODADA_S, dormiu)

    def test_rajada_no_comeco_recupera_tudo(self):
        # a, b, c falham 2× cada → para a rodada; na segunda rodada (5 min depois) tudo responde
        pend, ok, dormiu, tent, err = self.rodar({"a": 2, "b": 2, "c": 2}, ["a", "b", "c", "d", "e"])
        self.assertEqual(pend, [])
        self.assertEqual(sorted(ok), ["a", "b", "c", "d", "e"])
        self.assertEqual(tent["d"], 1)                       # d e e não foram tentadas na 1ª rodada
        self.assertEqual(dormiu.count(FS.SEGUNDA_RODADA_S), 1)
        self.assertIn("pulando o resto da rodada (d em diante)", err)

    def test_falha_isolada_volta_no_fim(self):
        pend, ok, _, tent, _ = self.rodar({"b": 2}, ["a", "b", "c"])
        self.assertEqual((pend, ok), ([], ["a", "c", "b"]))
        self.assertEqual(tent["b"], 3)

    def test_shopee_fora_desiste_depois_da_segunda(self):
        q = ["a", "b", "c", "d"]
        pend, ok, dormiu, tent, err = self.rodar({x: 99 for x in q}, q)
        self.assertEqual((pend, ok), (q, []))
        self.assertEqual(dormiu.count(FS.SEGUNDA_RODADA_S), 1)   # uma segunda rodada só
        self.assertNotIn("d", tent)                               # 3 falhas seguidas também na segunda rodada
        self.assertIn("depois da segunda rodada", err)

    def test_ctrl_c_nao_vira_falha(self):
        def buscar(q):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            FS.coletar(buscar, ["a"], dormir=lambda s: None, emitir=lambda *a, **k: None)


class TestLojasEmParalelo(unittest.TestCase):
    def test_ordem_e_erro_isolado(self):
        def api(servico, script, queries):
            if servico == "aliexpress_collector":
                raise RuntimeError("quebrou")
            return [{"loja": "shopee", "busca": q} for q in queries]
        with mock.patch.object(W, "rodar_api", api), \
                mock.patch.object(W, "buscar_kabum", lambda b: [{"loja": "kabum", "busca": s} for s in b]):
            r = W.buscar_todas({"shopee": {"x": ["cpu"]}, "aliexpress": {"y": ["cpu"]}, "kabum": {"z": ["cpu"]}})
        self.assertEqual([o["loja"] for o in r], ["shopee", "kabum"])

    def test_timeout_fica_com_o_que_chegou(self):
        linha = json.dumps({"loja": "shopee", "busca": "x", "id": "1"})
        erro = W.subprocess.TimeoutExpired(["docker"], 1, output=(linha + "\n").encode(), stderr=b"")
        with mock.patch.object(W.subprocess, "run", side_effect=erro), mock.patch.object(W.os.path, "isdir", lambda p: True):
            self.assertEqual(W.rodar_api("shopee_collector", "fetch_shopee.py", ["x"]), [json.loads(linha)])

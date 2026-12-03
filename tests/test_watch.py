"""Testes do xeon-watch sem rede, sem Discord e sem a plataforma.

    python3 -m unittest discover -s tests -t .

Cobrem o que já deu problema: o ML recusando tudo em silêncio (23/11–02/12/2026), coleta zerada por falta de DNS
(01/12/2026), aviso repetido no Discord e a leitura de capacidade dos títulos.
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN_ML = "/opt/mercadolivre-auth/ml-token.json"


def carregar():
    spec = importlib.util.spec_from_file_location("watch_teste", os.path.join(RAIZ, "watch.py"))
    m = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "argv", ["teste"]):
        spec.loader.exec_module(m)
    m.log = lambda msg: None
    m.time = mock.Mock(sleep=lambda s: None, time=__import__("time").time)
    return m


W = carregar()


def http_erro(codigo):
    return urllib.error.HTTPError("https://api", codigo, "x", {}, io.BytesIO(b""))


class FakeML:
    """Imita o mlauth: busca devolve N produtos; ofertas seguem a lista `respostas` (código HTTP ou lista de ofertas)."""

    def __init__(self, n_produtos, respostas):
        self.n, self.respostas, self.ofertas_pedidas = n_produtos, list(respostas), 0

    def access_token(self):
        return "tok"

    def get(self, caminho, token):
        if caminho.startswith("/products/search"):
            return {"results": [{"id": f"MLB{i}", "name": f"Produto {i}"} for i in range(self.n)]}
        if caminho.endswith("/items"):
            self.ofertas_pedidas += 1
            r = self.respostas.pop(0) if self.respostas else 403
            if isinstance(r, int):
                raise http_erro(r)
            return {"results": r}
        return {}


def existe_token(caminho, _orig=os.path.exists):
    return True if caminho == TOKEN_ML else _orig(caminho)


class TestMercadoLivre(unittest.TestCase):
    def setUp(self):
        W.MOTIVO_VAZIA.clear()

    def rodar(self, fake, buscas=("a", "b", "c")):
        with mock.patch.object(W, "mlauth", fake), mock.patch("os.path.exists", existe_token):
            return W.mercadolivre(list(buscas))

    def test_para_no_quinto_403(self):
        fake = FakeML(20, [403] * 100)
        self.assertEqual(self.rodar(fake), [])
        self.assertEqual(fake.ofertas_pedidas, W.ML_RECUSAS_SEGUIDAS)   # antes: 60 chamadas e 60 linhas de erro
        self.assertIn("403", W.MOTIVO_VAZIA["mercadolivre"])

    def test_404_nao_conta_e_sucesso_zera(self):
        oferta = [{"item_id": "MLB999", "price": 100.0}]
        fake = FakeML(10, [403, 403, 403, 403, oferta, 403, 403, 404, 403, 403])
        out = self.rodar(fake, buscas=("a",))
        self.assertEqual(len(out), 1)
        self.assertEqual(fake.ofertas_pedidas, 10)
        self.assertNotIn("mercadolivre", W.MOTIVO_VAZIA)

    def test_sem_token_pula_sem_erro(self):
        with mock.patch.object(W, "mlauth", FakeML(1, [])), mock.patch("os.path.exists", lambda p: False):
            self.assertEqual(W.mercadolivre(["a"]), [])


class TestAvisos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xeon-teste-")
        self.enviados = []
        self.p = [mock.patch.object(W, "AVISOS", os.path.join(self.tmp, "avisos.json")),
                  mock.patch.object(W, "discord", lambda texto=None, embeds=None: self.enviados.append(texto))]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def test_loja_vazia_avisa_uma_vez_por_dia(self):
        W.avisar_vazias(["mercadolivre"], todas=False, enviar=True)
        W.avisar_vazias(["mercadolivre"], todas=False, enviar=True)
        self.assertEqual(len(self.enviados), 1)
        W.avisar_vazias(["mercadolivre", "kabum"], todas=False, enviar=True)  # conjunto novo: avisa
        self.assertEqual(len(self.enviados), 2)

    def test_coleta_zerada_avisa_sempre(self):
        W.avisar_vazias(["shopee"], todas=True, enviar=True)
        W.avisar_vazias(["shopee"], todas=True, enviar=True)
        self.assertEqual(len(self.enviados), 2)
        self.assertIn("zerada", self.enviados[0])

    def test_sem_enviar_nao_manda(self):
        W.avisar_vazias(["shopee"], todas=True, enviar=False)
        self.assertEqual(self.enviados, [])

    def test_estado_corrompido_nao_quebra(self):
        with open(W.AVISOS, "w") as f:
            f.write("{quebrado")
        W.avisar_vazias(["shopee"], todas=False, enviar=True)
        self.assertEqual(len(self.enviados), 1)
        json.load(open(W.AVISOS))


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


class TestConfig(unittest.TestCase):
    def test_categorias_validas(self):
        lojas = {"shopee", "aliexpress", "kabum", "mercadolivre"}
        for cid, cat in W.CFG["categorias"].items():
            with self.subTest(cat=cid):
                self.assertTrue(set(cat["buscas"]) <= lojas, f"loja desconhecida: {set(cat['buscas']) - lojas}")
                self.assertTrue(any(cat["buscas"].values()), "categoria sem nenhuma busca")


if __name__ == "__main__":
    unittest.main()

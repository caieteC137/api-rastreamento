import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

from app.domain import BusinessError, cadastrar_produto, definir_destino, movimentar


class DomainTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 10, 22, 10, tzinfo=UTC)
        self.origin, self.destination, self.other = uuid4(), uuid4(), uuid4()
        self.product, self.initial = cadastrar_produto(
            "PRD-01", "Motor", None, self.origin, "operador", self.start
        )

    def plan(self, product=None, destination=None, instant=None):
        product = product or self.product
        return definir_destino(
            product,
            destination or self.destination,
            product.versao,
            "operador",
            instant or self.start + timedelta(minutes=1),
        )

    def move(self, product, kind, instant=None, last=None, expected=None):
        instant = instant or self.start + timedelta(minutes=2)
        return movimentar(
            product,
            kind,
            instant,
            expected or product.versao,
            "operador",
            None,
            last or self.start,
            self.start + timedelta(hours=1),
        )

    def assert_error(self, code, function, *args):
        with self.assertRaises(BusinessError) as raised:
            function(*args)
        self.assertEqual(raised.exception.code, code)

    def test_ct002_cadastro(self):
        self.assertEqual((self.product.status, self.product.versao), ("NO_LOCAL", 1))
        self.assertEqual(self.product.localAtualId, self.origin)
        self.assertEqual(self.product.ultimoLocalConfirmadoId, self.origin)
        self.assertIsNone(self.product.proximoDestinoId)
        self.assertEqual((self.initial.tipo, self.initial.sequencia), ("CADASTRO", 1))
        self.assertIsNone(self.initial.origemId)
        self.assertEqual(self.initial.destinoId, self.origin)

    def test_ct004_ct011_planejar_substituir_remover_noop(self):
        planned, event = self.plan()
        self.assertEqual(planned.localAtualId, self.origin)
        self.assertEqual(planned.proximoDestinoId, self.destination)
        self.assertIsNone(event.destinoAnteriorId)
        same, event = self.plan(planned)
        self.assertEqual(same, planned)
        self.assertIsNone(event)
        changed, event = self.plan(planned, self.other)
        self.assertEqual(event.destinoAnteriorId, self.destination)
        self.assertEqual(event.destinoId, self.other)
        cleared, event = definir_destino(changed, None, changed.versao, "operador", self.start)
        self.assertIsNone(cleared.proximoDestinoId)
        self.assertEqual(event.destinoAnteriorId, self.other)
        self.assertEqual(cleared.versao, 4)
        same, event = definir_destino(cleared, None, 4, "operador", self.start)
        self.assertEqual(same.versao, 4)
        self.assertIsNone(event)

    def test_j01_saida_chegada_e_retorno(self):
        planned, plan_event = self.plan()
        transit, departure = self.move(planned, "SAIDA")
        self.assertEqual((transit.status, transit.versao), ("EM_TRANSITO", 3))
        self.assertIsNone(transit.localAtualId)
        self.assertEqual(transit.ultimoLocalConfirmadoId, self.origin)
        self.assertEqual(departure.destinoAnteriorId, self.destination)
        arrived, arrival = self.move(transit, "CHEGADA", last=departure.ocorridoEm)
        self.assertEqual((arrived.status, arrived.versao), ("NO_LOCAL", 4))
        self.assertEqual(arrived.localAtualId, self.destination)
        self.assertEqual(arrived.ultimoLocalConfirmadoId, self.destination)
        self.assertIsNone(arrived.proximoDestinoId)
        self.assertEqual(arrival.origemId, self.origin)
        self.assertEqual(
            [e.sequencia for e in [self.initial, plan_event, departure, arrival]], [1, 2, 3, 4]
        )
        return_plan, _ = self.plan(arrived, self.origin)
        return_transit, _ = self.move(return_plan, "SAIDA")
        returned, _ = self.move(return_transit, "CHEGADA")
        self.assertEqual(returned.localAtualId, self.origin)

    def test_transicoes_invalidas_e_versao(self):
        self.assert_error("ESTADO_INVALIDO", self.move, self.product, "SAIDA")
        self.assert_error("ESTADO_INVALIDO", self.move, self.product, "CHEGADA")
        self.assert_error("REQUISICAO_INVALIDA", self.move, self.product, "CADASTRO")
        self.assert_error("DESTINO_INVALIDO", self.plan, self.product, self.origin)
        planned, _ = self.plan()
        transit, _ = self.move(planned, "SAIDA")
        self.assert_error("ESTADO_INVALIDO", self.plan, transit)
        self.assert_error("ESTADO_INVALIDO", self.move, transit, "SAIDA")
        self.assert_error(
            "VERSAO_CONFLITANTE",
            definir_destino,
            planned,
            self.destination,
            1,
            "operador",
            self.start,
        )
        self.assert_error("VERSAO_CONFLITANTE", self.move, planned, "SAIDA", None, None, 1)
        self.assertEqual(self.product.versao, 1)

    def test_rn06_ordem_fisica_fuso_igualdade_e_plano_posterior(self):
        planned, plan_event = self.plan(instant=self.start + timedelta(minutes=10))
        delayed = self.start + timedelta(minutes=2)
        transit, event = self.move(planned, "SAIDA", delayed)
        self.assertLess(event.ocorridoEm, plan_event.ocorridoEm)
        arrived, _ = self.move(transit, "CHEGADA", delayed, delayed)
        self.assertEqual(arrived.status, "NO_LOCAL")
        local_time = self.start.astimezone(timezone(timedelta(hours=-3)))
        _, event = self.move(planned, "SAIDA", local_time)
        self.assertEqual(event.ocorridoEm.tzinfo, UTC)
        self.assert_error(
            "DATA_MOVIMENTACAO_INVALIDA",
            self.move,
            planned,
            "SAIDA",
            self.start - timedelta(seconds=1),
        )
        self.assert_error(
            "DATA_MOVIMENTACAO_INVALIDA",
            self.move,
            planned,
            "SAIDA",
            self.start + timedelta(hours=2),
        )
        self.assert_error(
            "REQUISICAO_INVALIDA", self.move, planned, "SAIDA", self.start.replace(tzinfo=None)
        )
        self.assert_error(
            "DATA_MOVIMENTACAO_INVALIDA", self.move, transit, "CHEGADA", self.start, delayed
        )

    def test_erros_nao_mutam_o_produto(self):
        original = replace(self.product)
        self.assert_error("DESTINO_INVALIDO", self.plan, self.product, self.origin)
        self.assertEqual(original, self.product)


if __name__ == "__main__":
    unittest.main()

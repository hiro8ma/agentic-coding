"""注文の API と在庫の結合テスト。"""

from __future__ import annotations

import unittest

from shop.testing import api_client, stock


class PlaceOrderTest(unittest.TestCase):
    def test_conflict_when_stock_cannot_be_reserved(self) -> None:
        """API-1 在庫を引き当てられなければ409を返し、注文を作らない"""
        stock.set("SKU-100", 0)
        response = api_client().post("/orders", json={"sku": "SKU-100", "qty": 1})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(api_client().get("/orders").json(), [])

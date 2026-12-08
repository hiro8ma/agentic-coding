"""税込の計算と送料の判定の単体テスト。"""

from __future__ import annotations

import unittest

from shop.pricing import is_free_shipping, tax_included


class PricingTest(unittest.TestCase):
    def test_tax_included_rounds_down(self) -> None:
        """CALC-1 税抜4,545円は税込4,999円"""
        self.assertEqual(tax_included(4545), 4999)

    def test_free_shipping_from_tax_included_5000(self) -> None:
        """REQ-1 税抜4,546円は税込5,000円で送料無料"""
        self.assertTrue(is_free_shipping(4546))

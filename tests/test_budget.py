from unittest import TestCase
from app import RenderBudget

class BudgetTests(TestCase):
    def test_sustained_load_and_recovery(self):
        b=RenderBudget()
        for i in range(6):
            b.record(i,i+.02)
        self.assertFalse(b.ready(5.021,False))
        self.assertTrue(b.ready(5.021,True))
        self.assertTrue(b.ready(5.034,False))
        b.record(7,7.004)
        self.assertTrue(b.ready(7.005,False))

    def test_spike(self):
        b=RenderBudget()
        b.record(1,1.08)
        b.record(2,2.003)
        self.assertTrue(b.ready(2.004,False))

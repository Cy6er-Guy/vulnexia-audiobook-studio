import unittest
from scripts.capacity_creative import estimate

class CapacityTest(unittest.TestCase):
    def test_budget_and_no_activation(self):
        r=estimate(45,20,.1,.03,30,transient_ram_gib=6,ram_budget_gib=10)
        self.assertEqual(r["daily_minutes"],670)
        self.assertTrue(r["technical_estimate_ok"])
        self.assertFalse(r["activation_authorized"])

    def test_time_disk_and_unknown_ram(self):
        self.assertFalse(estimate(120,60,1,1,30)["technical_estimate_ok"])
        self.assertIsNone(estimate(45,20,.1,.03,30)["ram_ok"])
        self.assertFalse(estimate(45,20,.1,.03,30,transient_ram_gib=20,ram_budget_gib=10)["ram_ok"])

    def test_invalid_numbers(self):
        for v in (0,-1,float("nan"),float("inf")):
            with self.assertRaises(ValueError): estimate(v,20,.1,.03,30)
        with self.assertRaises(ValueError): estimate(45,20,.1,.03,30,days=7)

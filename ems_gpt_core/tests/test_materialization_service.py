import pathlib
import sys
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from materialization_service import materialize_hp_channel_energy


class HpMaterializationTests(unittest.TestCase):
    def test_absent_channel_is_unknown_not_zero(self):
        self.assertIsNone(materialize_hp_channel_energy(None, 0, 15, 12))

    def test_partial_channel_is_unknown_below_coverage_threshold(self):
        self.assertIsNone(materialize_hp_channel_energy(900., 11, 15, 12))
        self.assertIsNone(materialize_hp_channel_energy(900., 15, 11, 12))

    def test_complete_measured_zero_remains_zero(self):
        self.assertEqual(materialize_hp_channel_energy(0., 15, 15, 12), 0.)

    def test_complete_nonzero_power_converts_to_slot_energy(self):
        self.assertAlmostEqual(materialize_hp_channel_energy(1200., 12, 15, 12), .3)


if __name__ == "__main__":
    unittest.main()

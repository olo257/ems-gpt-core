from datetime import datetime, timezone
from unittest import TestCase
from temperature_service import neighbor_mean, SLOT, SOURCE, ESTIMATED_SOURCE, sqltime

T = datetime(2026, 1, 1, 9, tzinfo=timezone.utc)

def row(offset, value, source=SOURCE):
    return dict(slot_start_utc=sqltime(T+offset*SLOT), temperature_c=value, source=source)

class NeighborMeanTests(TestCase):
    def mean(self, *rows):
        return neighbor_mean(rows,T,(-50,55))

    def test_isolated_gap_across_hour(self):
        self.assertAlmostEqual(self.mean(row(-1,5),row(1,5.5)),5.25)

    def test_no_extrapolation_or_wider_gap(self):
        self.assertIsNone(self.mean(row(-1,5)))
        self.assertIsNone(self.mean(row(-1,5),row(2,7)))

    def test_no_chained_estimates(self):
        self.assertIsNone(self.mean(row(-1,5,ESTIMATED_SOURCE),row(1,7)))

    def test_zero_and_constant_valid(self):
        self.assertEqual(self.mean(row(-1,0),row(1,0)),0)
        self.assertEqual(self.mean(row(-1,21),row(1,21)),21)

    def test_invalid_values_not_interpolated(self):
        for v in (None,float('nan'),float('inf'),100,True):
            self.assertIsNone(self.mean(row(-1,v),row(1,5)))

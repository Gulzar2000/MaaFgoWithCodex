import unittest
from unittest.mock import Mock

import numpy as np

from formation_test_support import formation


class EquipListMatchTests(unittest.TestCase):
    def setUp(self):
        self.action = formation.AutoFormationFromChaldea()
        self.action.sx = self.action.sy = 1.0
        self.template = np.random.default_rng(7).integers(0, 256, (56, 147, 3), np.uint8)

    def test_obscured_edge_keeps_card_center(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[614:670, 298:445] = self.template
        frame[614:617, 298:445] = 255 - self.template[:3]
        full = self.action._match_template(frame, self.template)
        self.assertTrue(0.87 <= full[0] < 0.90, full)
        self.action._shot = lambda: frame
        hit = self.action._find_equip_in_still_list(self.template, 'test', 0)
        self.assertGreater(hit[0], 0.93)
        self.assertEqual(hit[1], (371, 642))

    def test_disagreement_does_not_promote_candidate(self):
        full = (0.891, (371, 642))
        for second in [(0.98, (556, 642)), (0.92, (371, 642)), None]:
            self.action._match_template = Mock(side_effect=[full, second])
            self.assertEqual(self.action._match_equip_list_card(None, self.template), full)

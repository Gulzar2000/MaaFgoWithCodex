import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import raid,json

class RaidTests(unittest.TestCase):
    def test_history_and_target(self):
        with tempfile.TemporaryDirectory() as folder, patch('winsound.MessageBeep'):
            root=Path(folder)
            with patch('builtins.input',return_value='甲 超级'):
                a=raid.choose(root)
            raid.context(a,'halt',root)
            for n in range(5):
                raid.record(a,'halt',dict(quest='visible',lesson=str(n)),root)
            self.assertEqual(raid.context(a,'halt',root)['unverified_notes'],['4','3','2'])
            self.assertFalse(raid.context('乙','halt',root)['unverified_notes'])
            self.assertFalse(raid.context(a,'hung',root)['unverified_notes'])
            self.assertEqual(raid.record(a,'halt',{},root),'unknown')
            self.assertEqual(raid.record(a,'halt',dict(quest='gone'),root),'gone')
            with patch('builtins.input',return_value=a),self.assertRaises(ValueError):
                raid.choose(root)
            with patch('builtins.input',return_value='乙 超级'):
                self.assertEqual(raid.choose(root),'乙 超级')


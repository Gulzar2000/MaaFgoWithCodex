import unittest
from unittest.mock import patch
from PIL import Image
import route

class FriendTest(unittest.TestCase):
    def setUp(self):
        self.frame=Image.new('RGB',(932,524),'#243648')
        for key,box in route.FRIEND_BOXES.items():
            self.frame.paste(route._friend_crop(key),box)

    def test_missing_region(self):
        self.assertTrue(route.friend_prompt(self.frame))
        for box in route.FRIEND_BOXES.values():
            other=self.frame.copy()
            other.paste('black',box)
            self.assertFalse(route.friend_prompt(other))

    def test_two_frames_and_left_button(self):
        with patch.object(route.o,'frame',return_value=self.frame) as grab, patch.object(route.o,'adb') as adb, patch.object(route.refill,'guard') as guard, patch.object(route.time,'sleep'):
            self.assertTrue(route.decline_friend(self.frame))
            adb.assert_called_once_with('shell:input tap 240 448')
            guard.assert_called_once()
            grab.return_value=self.frame.copy()
            grab.return_value.paste('black',route.FRIEND_BOXES['end'])
            self.assertFalse(route.decline_friend(self.frame))
            adb.assert_called_once()

    def test_no_second_tap_when_prompt_stays(self):
        # Stop the test after two observations of the unchanged dialog.
        with patch.object(route.o,'frame',side_effect=[self.frame]*3+[RuntimeError('stop test')]), \
             patch.object(route.o,'adb') as adb, patch.object(route.refill,'guard'), \
             patch.object(route.time,'sleep'), patch.object(route,'target',return_value=None):
            with self.assertRaisesRegex(RuntimeError,'stop test'):
                route.advance({},start='exit')
            adb.assert_called_once_with('shell:input tap 240 448')

if __name__=='__main__': unittest.main()

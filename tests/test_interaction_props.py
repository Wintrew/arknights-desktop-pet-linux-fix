import unittest

from deskpet.animation.actions.use_item import clipboard_image
from deskpet.animation.interaction_props import INTERACTION_PROPS
from deskpet.animation.rig import Rig


class InteractionPropTests(unittest.TestCase):
    def test_clipboard_is_the_same_attachment_used_by_the_base_rig(self):
        prop = INTERACTION_PROPS["clipboard"]
        rig = Rig(prop.source_role)
        self.addCleanup(rig.close)
        image = clipboard_image(prop.source_role)
        self.assertEqual(image, rig.clipboard_image)
        self.assertTrue(image.hasAlphaChannel())
        u, v = prop.grip
        self.assertGreater(image.pixelColor(round(u*(image.width()-1)), round(v*(image.height()-1))).alpha(), 128)

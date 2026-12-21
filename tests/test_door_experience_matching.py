"""Cross-language retrieval of door hardware guidance, without fixing AI answers."""
import unittest
from belive.relevance import match_score, location_scope


class DoorExperienceMatchingTests(unittest.TestCase):
    question='What should I do when a room door handle falls off and the latch will not hold?'

    def test_equivalent_english_chinese_and_malay_find_the_lesson(self):
        for text in ('The door knob came off and the door lock cannot secure the room.',
                     '房间门把手掉了，门扣不住，还能安全出入，怎么办？',
                     'Pemegang pintu bilik tercabut dan pintu tak boleh dikunci.'):
            with self.subTest(text=text):
                self.assertGreater(match_score(text,self.question),0)
                self.assertEqual(location_scope(text),'AFFECTED_AREA')

    def test_door_guidance_does_not_match_other_support_topics(self):
        for text in ('My phone cannot connect to Wi-Fi.', '洗衣机显示 F06。',
                     'How do I pay my deposit?', '门禁卡丢了，怎么补办？',
                     'Where do I track my support request?'):
            with self.subTest(text=text):
                self.assertEqual(match_score(text,self.question),0)


if __name__=='__main__':unittest.main()

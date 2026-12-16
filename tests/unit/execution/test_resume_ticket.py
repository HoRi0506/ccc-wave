import unittest

from resume_ticket import eligible


class Recovery(unittest.TestCase):
    def test_preserve_rank(self):
        first, second = 'a'*64, 'b'*64
        self.assertTrue(eligible(-9, second, [first, second], 0))

    def test_no_retry(self):
        ticket = 'a'*64
        for status, queue, attempt in [
            (-15, [ticket], 0), (1, [ticket], 0), (0, [ticket], 0),
            (-9, [ticket], 1), (-9, [], 0), (-9, [ticket, ticket], 0),
            (-9, [ticket], False), (-9, [ticket, 'bad'], 0),
            (-9, [ticket, {}], 0), (-9, [ticket]+[str(i)*64 for i in range(8)], 0),
        ]:
            with self.subTest(status=status, queue=queue, attempt=attempt):
                self.assertFalse(eligible(status, ticket, queue, attempt))

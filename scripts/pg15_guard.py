import unittest
from pg15 import guard


class Safety(unittest.TestCase):
    def test_exact_target_only(self):
        expected = 'postgresql+asyncpg://fixture:secret@127.0.0.1:49123/postgres'
        guard(expected, expected)
        for bad in (expected.replace('127.0.0.1', 'example.invalid'),
                    expected.replace('49123', '5432'), expected + '?host=example.invalid',
                    expected.replace('fixture', 'postgres'), ''):
            with self.subTest(target=bad), self.assertRaises(RuntimeError):
                guard(bad, expected)


if __name__ == '__main__':
    unittest.main()

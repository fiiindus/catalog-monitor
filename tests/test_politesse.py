import os
import unittest
from unittest.mock import patch

from types import SimpleNamespace

from scanners.politesse import AccesRestreint, temporiser_demarrage, verifier_restriction


class PolitesseTests(unittest.TestCase):
    @patch("time.time", return_value=1000)
    def test_retry_after(self, clock):
        for value, expected in [
            ("7200", 8200), ("Thu, 01 Jan 1970 02:00:00 GMT", 7200),
            ("incorrect", 4600), ("", 4600),
        ]:
            with self.subTest(value=value), self.assertRaises(AccesRestreint) as caught:
                verifier_restriction(SimpleNamespace(status_code=429, headers={"Retry-After": value}))
            self.assertEqual(caught.exception.reprise, expected)

    @patch("scanners.politesse.time.sleep")
    @patch("scanners.politesse._RANDOM.uniform", return_value=3.25)
    def test_start_jitter_delays_without_network_call(
        self,
        random_uniform,
        sleep,
    ):
        attente = temporiser_demarrage("Boutique")

        self.assertEqual(3.25, attente)
        random_uniform.assert_called_once_with(0.75, 8.0)
        sleep.assert_called_once_with(3.25)

    @patch("scanners.politesse.time.sleep")
    def test_start_jitter_can_be_disabled_for_diagnostics(self, sleep):
        with patch.dict(
            os.environ,
            {"TRACKER_DISABLE_START_JITTER": "1"},
        ):
            self.assertEqual(0.0, temporiser_demarrage("Boutique"))

        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()

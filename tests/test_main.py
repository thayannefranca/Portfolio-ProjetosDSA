import unittest
from pathlib import Path

import main


class TestSimulationProject(unittest.TestCase):

    def test_available_minutes(self):
        config = main.SimulationConfig(
            shifts_per_day=2,
            hours_per_shift=8
        )
        self.assertEqual(config.available_minutes, 960)

    def test_default_output_dir(self):
        config = main.SimulationConfig()
        self.assertEqual(config.output_dir, Path("outputs_v3"))

    def test_setup_time_first_lob(self):
        config = main.SimulationConfig()
        result = main.setup_time_between_lobs(None, "LOB_A", config)
        self.assertEqual(result, 0.0)

    def test_setup_time_same_lob(self):
        config = main.SimulationConfig()
        result = main.setup_time_between_lobs("LOB_A", "LOB_A", config)
        self.assertEqual(result, 5.0)

    def test_setup_time_different_lob(self):
        config = main.SimulationConfig()
        result = main.setup_time_between_lobs("LOB_A", "LOB_B", config)
        self.assertEqual(result, 12.0)


if __name__ == "__main__":
    unittest.main()
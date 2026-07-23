import json
import unittest
from pathlib import Path

import pandas as pd

from backend.app.main import (
    jobs_store,
    multiconductor_bus_voltage_kv,
    run_analysis,
)


class MulticonductorBusVoltageTest(unittest.TestCase):
    def test_phase_indexed_bus_voltage_is_reduced_to_a_scalar(self):
        index = pd.MultiIndex.from_product(
            [[7], [0, 1, 2, 3]], names=["index", "phase"]
        )
        bus_table = pd.DataFrame({"vn_kv": [69.0] * 4}, index=index)

        voltage_kv = multiconductor_bus_voltage_kv(bus_table, 7)

        self.assertIsInstance(voltage_kv, float)
        self.assertEqual(voltage_kv, 69.0)

    def test_inconsistent_phase_voltages_are_rejected(self):
        index = pd.MultiIndex.from_product(
            [[3], [0, 1, 2, 3]], names=["index", "phase"]
        )
        bus_table = pd.DataFrame(
            {"vn_kv": [138.0, 138.0, 69.0, 138.0]}, index=index
        )

        with self.assertRaisesRegex(ValueError, "inconsistent phase"):
            multiconductor_bus_voltage_kv(bus_table, 3)


class ThreePhasePowerflowRegressionTest(unittest.TestCase):
    def test_hawaii_grid_returns_physical_phase_results_without_analytical_fallback(self):
        fixture_path = Path(__file__).with_name("hawaii_grid.json")
        payload = json.loads(fixture_path.read_text())
        payload["project_id"] = payload["id"]

        response = run_analysis("threephase-powerflow", payload)
        job = jobs_store[response.data["job_id"]]

        self.assertFalse(
            any("Numerical solver exception" in entry for entry in job["logs"]),
            "\n".join(job["logs"]),
        )
        self.assertFalse(
            any(
                "physical-analytical fallback" in entry
                or "CCI solver did not converge" in entry
                for entry in job["logs"]
            ),
            "\n".join(job["logs"]),
        )
        expected_bus_ids = {
            bus["id"] for bus in payload["data"]["buses"]
        }
        actual_bus_ids = {
            result["id"] for result in job["results"]["busResults"]
        }
        self.assertEqual(actual_bus_ids, expected_bus_ids)
        self.assertTrue(
            any(
                result.get("vm_a") is not None
                and result.get("vm_b") is not None
                and result.get("vm_c") is not None
                for result in job["results"]["busResults"]
            )
        )
        self.assertGreater(
            max(
                result["v_mag"]
                for result in job["results"]["busResults"]
            )
            - min(
                result["v_mag"]
                for result in job["results"]["busResults"]
            ),
            0.01,
        )
        self.assertIn(
            "[INFO] Three-phase grid load flow successfully converged.",
            job["logs"],
        )

    def test_numerical_failure_is_not_reported_as_synthetic_phase_success(self):
        payload = {
            "project_id": "INVALID_THREE_PHASE",
            "data": {
                "buses": [
                    {
                        "id": "BUS_1",
                        "name": "Invalid",
                        "base_kv": None,
                        "type": "slack",
                    }
                ],
                "generators": [],
                "loads": [],
                "lines": [],
                "transformers": [],
            },
            "params": {},
        }

        response = run_analysis("threephase-powerflow", payload)
        job = jobs_store[response.data["job_id"]]

        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["results"]["busResults"], [])
        self.assertFalse(
            any(
                "physical-analytical fallback" in entry
                for entry in job["logs"]
            )
        )
        self.assertTrue(
            any(
                "No analytical substitute was returned" in entry
                for entry in job["logs"]
            )
        )


if __name__ == "__main__":
    unittest.main()

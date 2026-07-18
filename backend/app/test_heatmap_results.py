import unittest

from backend.app.main import ProjectSchema, jobs_store, run_analysis


def grid_payload(max_i_ka=0.5):
    return {
        "data": {
            "buses": [
                {"id": "BUS_1", "name": "Slack", "x": 0, "y": 0, "base_kv": 115, "type": "slack"},
                {"id": "BUS_2", "name": "Load", "x": 100, "y": 0, "base_kv": 115, "type": "pq"},
            ],
            "generators": [
                {
                    "id": "GEN_1",
                    "bus_id": "BUS_1",
                    "name": "Grid",
                    "p_mw": 50,
                    "q_mvar": 10,
                    "v_set_pu": 1.02,
                }
            ],
            "loads": [
                {"id": "LOAD_1", "bus_id": "BUS_2", "name": "Load", "p_mw": 20, "q_mvar": 5}
            ],
            "lines": [
                {
                    "id": "LINE_1",
                    "from_bus": "BUS_1",
                    "to_bus": "BUS_2",
                    "name": "Line",
                    "r_pu": 0.01,
                    "x_pu": 0.04,
                    "length_km": 10,
                    "max_i_ka": max_i_ka,
                }
            ],
            "transformers": [
                {
                    "id": "TF_1",
                    "from_bus": "BUS_1",
                    "to_bus": "BUS_2",
                    "name": "Transformer",
                    "r_pu": 0.01,
                    "x_pu": 0.08,
                    "tap": 1,
                    "sn_mva": 25,
                }
            ],
        },
        "params": {"tolerance": 1e-5, "max_iterations": 30},
    }


class HeatmapResultContractTest(unittest.TestCase):
    def test_powerflow_returns_authoritative_loading_percent(self):
        response = run_analysis("powerflow", grid_payload())
        results = jobs_store[response.data["job_id"]]["results"]

        self.assertGreater(results["lineResults"][0]["loading_percent"], 0)
        self.assertGreater(results["transformerResults"][0]["loading_percent"], 0)

    def test_invalid_explicit_rating_does_not_become_a_default_rating(self):
        response = run_analysis("powerflow", grid_payload(max_i_ka=0))
        results = jobs_store[response.data["job_id"]]["results"]

        self.assertNotIn("loading_percent", results["lineResults"][0])

    def test_project_schema_preserves_transformers_ratings_and_geodata(self):
        payload = grid_payload()["data"]
        payload["lines"][0]["coordinates"] = [{"lat": 33.1, "lng": -117.8}, {"lat": 33.2, "lng": -117.7}]
        payload["transformers"][0]["df"] = 0.9
        payload["transformers"][0]["parallel"] = 2
        project = ProjectSchema(name="Rated grid", description="Contract fixture", data=payload)
        serialized = project.model_dump()["data"]

        self.assertEqual(serialized["lines"][0]["max_i_ka"], 0.5)
        self.assertEqual(len(serialized["lines"][0]["coordinates"]), 2)
        self.assertEqual(serialized["transformers"][0]["sn_mva"], 25)
        self.assertEqual(serialized["transformers"][0]["df"], 0.9)
        self.assertEqual(serialized["transformers"][0]["parallel"], 2)


if __name__ == "__main__":
    unittest.main()

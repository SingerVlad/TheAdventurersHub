import json
import unittest
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "model-integrity.json"


class ModelFixtureIntegrityTests(unittest.TestCase):
    def test_referencias_de_datos_ficticios_resuelven(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        user_ids = {user["_id"] for user in data["usuarios"]}
        campaign_ids = {campaign["_id"] for campaign in data["campanas"]}

        for campaign in data["campanas"]:
            self.assertIn(campaign["dm_id"], user_ids)
            self.assertTrue(set(campaign["jugadores"]).issubset(user_ids))
        for asset in data["assets"]:
            self.assertIn(asset["usuario_id"], user_ids)
            if asset["campana_id"] is not None:
                self.assertIn(asset["campana_id"], campaign_ids)
        for log in data["logs_generacion"]:
            self.assertIn(log["usuario_id"], user_ids)


if __name__ == "__main__":
    unittest.main()

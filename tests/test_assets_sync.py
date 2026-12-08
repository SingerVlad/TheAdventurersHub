import base64
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import jwt
from bson import ObjectId

os.environ.setdefault("SECRET_KEY", "test-only-key-with-more-than-32-bytes")
os.environ.setdefault("APP_ENV", "test")

import app as application


PNG_MAGIC = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
PNG_MAGIC_B64 = base64.b64encode(PNG_MAGIC).decode("ascii")


class AssetSyncTests(unittest.TestCase):
    def setUp(self):
        application.app.config["TESTING"] = True
        self.client = application.app.test_client()
        self.user_id = ObjectId()

    def make_token(self):
        now = datetime.now(timezone.utc)
        return jwt.encode(
            {
                "usuario_id": str(self.user_id),
                "iat": now,
                "iss": application.app.config["JWT_ISSUER"],
                "csrf": "csrf-token-for-tests",
                "exp": now + timedelta(minutes=5),
            },
            application.app.config["SECRET_KEY"],
            algorithm="HS256",
        )

    def auth(self):
        self.client.set_cookie(
            application.app.config["JWT_COOKIE_NAME"],
            self.make_token(),
            path="/api",
        )
        return {"X-CSRF-Token": "csrf-token-for-tests"}

    def fake_db(self, **collections):
        users = MagicMock()
        users.find_one.return_value = {"_id": self.user_id, "username": "adventurer"}
        rate_limits = MagicMock()
        rate_limits.find_one_and_update.return_value = {"count": 1}
        data = SimpleNamespace(usuarios=users, rate_limits=rate_limits)
        for name, value in collections.items():
            setattr(data, name, value)
        return data

    def test_vincular_rejects_asset_owned_by_another_user(self):
        asset_id = ObjectId()
        assets = MagicMock()
        assets.find_one.return_value = {"_id": asset_id, "usuario_id": ObjectId()}
        headers = self.auth()

        with patch.object(application.mongo, "db", self.fake_db(assets=assets)):
            response = self.client.post(
                f"/api/assets/{asset_id}/vincular",
                json={"campana_id": str(ObjectId())},
                headers=headers,
            )

        self.assertEqual(response.status_code, 403)

    def test_retrato_must_share_npc_campaign(self):
        npc_id = ObjectId()
        campana_destino = ObjectId()
        campana_del_npc = ObjectId()
        campanas = MagicMock()
        campanas.find_one.return_value = {
            "_id": campana_destino,
            "dm_id": self.user_id,
            "jugadores": [],
        }
        assets = MagicMock()
        assets.find_one.return_value = {
            "_id": npc_id,
            "usuario_id": self.user_id,
            "tipo": "NPC",
            "campana_id": campana_del_npc,
        }
        db = self.fake_db(assets=assets, campanas=campanas)
        headers = self.auth()

        with patch.object(application.mongo, "db", db):
            response = self.client.post(
                "/api/assets/guardar-imagen",
                json={
                    "image_b64": PNG_MAGIC_B64,
                    "campana_id": str(campana_destino),
                    "npc_id": str(npc_id),
                },
                headers=headers,
            )

        self.assertEqual(response.status_code, 400)
        assets.insert_one.assert_not_called()


if __name__ == "__main__":
    unittest.main()

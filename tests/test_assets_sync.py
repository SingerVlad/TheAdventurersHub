import base64
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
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

    def test_vincular_rejects_linked_portrait(self):
        retrato_id = ObjectId()
        assets = MagicMock()
        assets.find_one.return_value = {
            "_id": retrato_id,
            "usuario_id": self.user_id,
            "tipo": "Retrato",
            "npc_id": ObjectId(),
            "campana_id": None,
        }
        headers = self.auth()

        with patch.object(application.mongo, "db", self.fake_db(assets=assets)):
            response = self.client.post(
                f"/api/assets/{retrato_id}/vincular",
                json={"campana_id": str(ObjectId())},
                headers=headers,
            )

        self.assertEqual(response.status_code, 409)
        assets.find_one_and_update.assert_not_called()

    def test_vincular_moves_asset_and_linked_portrait(self):
        asset_id = ObjectId()
        retrato_id = ObjectId()
        campana_id = ObjectId()
        uid = self.user_id

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "personal" / str(uid)).mkdir(parents=True)
            (root / "personal" / str(uid) / "npc.png").write_bytes(PNG_MAGIC)
            (root / "personal" / str(uid) / "retrato.png").write_bytes(PNG_MAGIC)

            asset = {
                "_id": asset_id,
                "usuario_id": uid,
                "tipo": "NPC",
                "campana_id": None,
                "estado_aprobacion": "Aprobado",
                "file_path": f"personal/{uid}/npc.png",
            }
            retrato = {
                "_id": retrato_id,
                "usuario_id": uid,
                "tipo": "Retrato",
                "npc_id": asset_id,
                "campana_id": None,
                "estado_aprobacion": "Aprobado",
                "file_path": f"personal/{uid}/retrato.png",
            }
            assets = MagicMock()
            assets.find_one.return_value = asset
            assets.find.return_value = [retrato]
            assets.find_one_and_update.side_effect = [
                {**asset, "campana_id": campana_id, "estado_aprobacion": "Pendiente"},
                {**retrato, "campana_id": campana_id, "estado_aprobacion": "Pendiente"},
            ]
            campanas = MagicMock()
            campanas.find_one.return_value = {
                "_id": campana_id,
                "nombre": "La Gesta",
                "foundry_dir": "La Gesta",
                "dm_id": uid,
                "jugadores": [],
            }
            db = self.fake_db(assets=assets, campanas=campanas)
            headers = self.auth()

            with patch.object(application.mongo, "db", db), patch.object(
                application, "FOUNDRY_DATA_PATH", root
            ):
                response = self.client.post(
                    f"/api/assets/{asset_id}/vincular",
                    json={"campana_id": str(campana_id)},
                    headers=headers,
                )

            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json["campana_id"], str(campana_id))
            self.assertEqual(assets.find_one_and_update.call_count, 2)
            self.assertEqual(assets.update_one.call_count, 2)
            self.assertFalse((root / "personal" / str(uid) / "npc.png").exists())
            self.assertFalse((root / "personal" / str(uid) / "retrato.png").exists())
            movidos = list((root / "La Gesta" / "adventurer").glob("*.png"))
            self.assertEqual(len(movidos), 2)

    def test_moderacion_propaga_estado_a_retratos(self):
        asset_id = ObjectId()
        campana_id = ObjectId()
        asset = {
            "_id": asset_id,
            "usuario_id": self.user_id,
            "tipo": "NPC",
            "campana_id": campana_id,
            "estado_aprobacion": "Pendiente",
        }
        assets = MagicMock()
        assets.find_one.return_value = asset
        assets.update_one.return_value.matched_count = 1
        campanas = MagicMock()
        campanas.find_one.return_value = {
            "_id": campana_id,
            "dm_id": self.user_id,
            "jugadores": [],
        }
        headers = self.auth()

        with patch.object(application.mongo, "db", self.fake_db(assets=assets, campanas=campanas)):
            response = self.client.post(
                f"/api/assets/{asset_id}/moderacion",
                json={"estado_aprobacion": "Aprobado"},
                headers=headers,
            )

        self.assertEqual(response.status_code, 200)
        assets.update_many.assert_called_once()
        filtro = assets.update_many.call_args.args[0]
        self.assertEqual(filtro["npc_id"], asset_id)
        self.assertEqual(filtro["campana_id"], campana_id)

    def test_borrado_elimina_retratos_vinculados(self):
        asset_id = ObjectId()
        retrato_id = ObjectId()
        asset = {
            "_id": asset_id,
            "usuario_id": self.user_id,
            "tipo": "NPC",
            "campana_id": None,
        }
        retrato = {"_id": retrato_id, "usuario_id": self.user_id, "npc_id": asset_id}
        assets = MagicMock()
        assets.find_one.return_value = asset
        assets.find.return_value = [retrato]
        headers = self.auth()

        with patch.object(application.mongo, "db", self.fake_db(assets=assets)):
            response = self.client.delete(f"/api/assets/{asset_id}", headers=headers)

        self.assertEqual(response.status_code, 200)
        assets.delete_many.assert_called_once_with({"_id": {"$in": [retrato_id]}})
        assets.delete_one.assert_called_once_with({"_id": asset_id})


    def test_vincular_rollback_si_falla_copia(self):
        asset_id = ObjectId()
        campana_id = ObjectId()
        uid = self.user_id

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "personal" / str(uid)).mkdir(parents=True)
            (root / "personal" / str(uid) / "npc.png").write_bytes(PNG_MAGIC)
            asset = {
                "_id": asset_id,
                "usuario_id": uid,
                "tipo": "NPC",
                "campana_id": None,
                "estado_aprobacion": "Aprobado",
                "file_path": f"personal/{uid}/npc.png",
            }
            assets = MagicMock()
            assets.find_one.return_value = asset
            assets.find.return_value = []
            assets.find_one_and_update.side_effect = [
                {**asset, "campana_id": campana_id, "estado_aprobacion": "Pendiente"},
            ]
            campanas = MagicMock()
            campanas.find_one.return_value = {
                "_id": campana_id,
                "nombre": "La Gesta",
                "foundry_dir": "La Gesta",
                "dm_id": uid,
                "jugadores": [],
            }
            db = self.fake_db(assets=assets, campanas=campanas)
            headers = self.auth()

            with patch.object(application.mongo, "db", db), patch.object(
                application, "FOUNDRY_DATA_PATH", root
            ), patch.object(application.shutil, "copy2", side_effect=OSError("disco lleno")):
                response = self.client.post(
                    f"/api/assets/{asset_id}/vincular",
                    json={"campana_id": str(campana_id)},
                    headers=headers,
                )

            self.assertEqual(response.status_code, 500)
            assets.update_one.assert_called_once_with(
                {"_id": asset_id},
                {
                    "$set": {
                        "campana_id": None,
                        "estado_aprobacion": "Aprobado",
                        "file_path": f"personal/{uid}/npc.png",
                    }
                },
            )
            self.assertFalse(list((root / "La Gesta").glob("**/*.png")))

    def test_vincular_rollback_si_un_retrato_no_se_reclama(self):
        asset_id = ObjectId()
        retrato_id = ObjectId()
        campana_id = ObjectId()
        uid = self.user_id
        asset = {
            "_id": asset_id,
            "usuario_id": uid,
            "tipo": "NPC",
            "campana_id": None,
            "estado_aprobacion": "Aprobado",
        }
        retrato = {
            "_id": retrato_id,
            "usuario_id": uid,
            "tipo": "Retrato",
            "npc_id": asset_id,
            "campana_id": None,
            "estado_aprobacion": "Aprobado",
        }
        assets = MagicMock()
        assets.find_one.return_value = asset
        assets.find.return_value = [retrato]
        assets.find_one_and_update.side_effect = [
            {**asset, "campana_id": campana_id, "estado_aprobacion": "Pendiente"},
            None,
        ]
        campanas = MagicMock()
        campanas.find_one.return_value = {
            "_id": campana_id,
            "nombre": "La Gesta",
            "foundry_dir": "La Gesta",
            "dm_id": uid,
            "jugadores": [],
        }
        headers = self.auth()

        with patch.object(application.mongo, "db", self.fake_db(assets=assets, campanas=campanas)):
            response = self.client.post(
                f"/api/assets/{asset_id}/vincular",
                json={"campana_id": str(campana_id)},
                headers=headers,
            )

        self.assertEqual(response.status_code, 409)
        assets.update_one.assert_called_once_with(
            {"_id": asset_id},
            {
                "$set": {
                    "campana_id": None,
                    "estado_aprobacion": "Aprobado",
                    "file_path": None,
                }
            },
        )


if __name__ == "__main__":
    unittest.main()

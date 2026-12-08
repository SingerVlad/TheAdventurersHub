import os
import re
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import jwt
from bson import ObjectId

os.environ["SECRET_KEY"] = "test-only-key-with-more-than-32-bytes"
os.environ["APP_ENV"] = "test"

import app as application


class CampaignInvitationTests(unittest.TestCase):
    def setUp(self):
        application.app.config["TESTING"] = True
        self.client = application.app.test_client()
        now = datetime.now(timezone.utc)
        self.user = {"_id": ObjectId(), "username": "dm_prueba"}
        token = jwt.encode(
            {
                "usuario_id": str(self.user["_id"]),
                "iat": now,
                "iss": application.app.config["JWT_ISSUER"],
                "csrf": "csrf-test",
                "exp": now + timedelta(minutes=5),
            },
            application.app.config["SECRET_KEY"],
            algorithm="HS256",
        )
        self.auth = {"Authorization": f"Bearer {token}"}

    def make_db(self, campaigns=None):
        users = MagicMock()
        users.find_one.return_value = self.user
        rate_limits = MagicMock()
        rate_limits.find_one_and_update.return_value = {"count": 1}
        return SimpleNamespace(
            usuarios=users,
            campanas=campaigns or MagicMock(),
            rate_limits=rate_limits,
        )

    def test_create_genera_y_persiste_codigo_de_ocho_caracteres(self):
        campaigns = MagicMock()
        campaigns.insert_one.return_value.inserted_id = ObjectId()
        fake_db = self.make_db(campaigns)
        with patch.object(application.mongo, "db", fake_db):
            response = self.client.post(
                "/api/campanas",
                json={"nombre": "Mesa ficticia"},
                headers=self.auth,
            )
        self.assertEqual(response.status_code, 201)
        code = response.json["codigo"]
        self.assertRegex(code, re.compile(r"^[A-HJ-NP-Z2-9]{8}$"))
        self.assertEqual(campaigns.insert_one.call_args.args[0]["codigo_invitacion"], code)

    def test_join_rechaza_longitud_distinta_de_ocho_antes_de_consultar(self):
        fake_db = self.make_db()
        with patch.object(application.mongo, "db", fake_db):
            response = self.client.post(
                "/api/campanas/unirse",
                json={"codigo": "ABC2345"},
                headers=self.auth,
            )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error"], "Código de invitación inválido")
        fake_db.campanas.find_one.assert_not_called()

    def test_join_normaliza_a_mayusculas_y_busca_codigo_de_ocho(self):
        fake_db = self.make_db()
        fake_db.campanas.find_one.return_value = None
        with patch.object(application.mongo, "db", fake_db):
            response = self.client.post(
                "/api/campanas/unirse",
                json={"codigo": "abcd2345"},
                headers=self.auth,
            )
        self.assertEqual(response.status_code, 404)
        fake_db.campanas.find_one.assert_called_once_with({"codigo_invitacion": "ABCD2345"})

    def test_preparacion_rechaza_codigo_legacy_invalido_sin_modificarlo(self):
        campaigns = MagicMock()
        campaigns.index_information.return_value = {}
        campaigns.find_one.return_value = {"codigo_invitacion": "ABC2345"}
        fake_db = SimpleNamespace(campanas=campaigns)
        with patch.object(application.mongo, "db", fake_db):
            with self.assertRaises(application.click.ClickException):
                application.preparar_indices()


if __name__ == "__main__":
    unittest.main()

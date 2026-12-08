import ast
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app.py"


class CampaignIndexContractTests(unittest.TestCase):
    def test_indices_cubren_filtros_y_ordenes_de_consulta(self):
        module = ast.parse(APP.read_text(encoding="utf-8"))
        prepare = next(
            node for node in module.body
            if isinstance(node, ast.FunctionDef) and node.name == "preparar_indices"
        )
        indexes = {}
        for node in ast.walk(prepare):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr != "create_index":
                continue
            collection_node = node.func.value
            collection = collection_node.attr if isinstance(collection_node, ast.Attribute) else collection_node.id
            key_expr = node.args[0]
            if isinstance(key_expr, ast.Constant):
                fields = (key_expr.value,)
            else:
                fields = tuple(pair.elts[0].value for pair in key_expr.elts)
            unique = any(
                item.arg == "unique" and isinstance(item.value, ast.Constant) and item.value.value
                for item in node.keywords
            )
            indexes.setdefault(collection, []).append((fields, unique))

        self.assertIn((("codigo_invitacion",), True), indexes["campanas"])
        self.assertIn((("dm_id",), False), indexes["campanas"])
        self.assertIn((("jugadores",), False), indexes["campanas"])
        self.assertIn((("usuario_id",), False), indexes["assets"])
        self.assertIn((("campana_id", "estado_aprobacion"), False), indexes["assets"])
        self.assertIn((("usuario_id", "fecha"), False), indexes["logs_generacion"])


if __name__ == "__main__":
    unittest.main()
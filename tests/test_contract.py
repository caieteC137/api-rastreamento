import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ContractTests(unittest.TestCase):
    def test_contrato_original_e_onze_rotas(self):
        contract = json.loads((ROOT / "app/openapi.json").read_text())
        original = json.loads((ROOT / "tests/fixtures/openapi-original.json").read_text())
        self.assertEqual(contract["paths"], original["paths"])
        self.assertEqual(contract["components"], original["components"])
        self.assertEqual(contract["openapi"], "3.0.3")
        operations = [
            (path, verb, op)
            for path, methods in contract["paths"].items()
            for verb, op in methods.items()
        ]
        self.assertEqual(len(operations), 11)
        self.assertEqual(len({op["operationId"] for _, _, op in operations}), 11)
        for path, verb, operation in operations:
            self.assertTrue(operation["x-required-permissions"])
            self.assertNotIn(verb, ("delete", "patch"))
            self.assertIn(operation["operationId"], (ROOT / "app/main.py").read_text())
            for param in re.findall(r"\{([^}]+)\}", path):
                self.assertIn(param, (ROOT / "app/main.py").read_text())

    def test_referencias_internas_resolvem(self):
        contract = json.loads((ROOT / "app/openapi.json").read_text())

        def walk(node):
            if isinstance(node, dict):
                if "$ref" in node:
                    reference = node["$ref"]
                    self.assertTrue(reference.startswith("#/"))
                    target = contract
                    for key in reference[2:].split("/"):
                        target = target[key]
                    self.assertIsNotNone(target)
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(contract)


if __name__ == "__main__":
    unittest.main()

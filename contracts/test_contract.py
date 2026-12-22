import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

CONTRACT_DIR = Path(__file__).parent / "v1"
SPEC = json.loads((CONTRACT_DIR / "openapi.json").read_text(encoding="utf-8"))
MOCKS = json.loads((CONTRACT_DIR / "mocks.json").read_text(encoding="utf-8"))
OPERATIONS = {
    operation["operationId"]: operation
    for methods in SPEC["paths"].values()
    for operation in methods.values()
}


class ContractFixturesTest(unittest.TestCase):
    def validate_schema(self, schema, example):
        # Keep OpenAPI component pointers resolvable from each schema root.
        validator = Draft202012Validator(
            {**schema, "components": SPEC["components"]},
            format_checker=FormatChecker(),
        )
        validator.validate(example)

    def test_each_operation_has_a_schema_valid_fixture(self):
        self.assertEqual(set(OPERATIONS), set(MOCKS) - {"_errors"})
        for name, operation in OPERATIONS.items():
            with self.subTest(operation=name):
                mock = MOCKS[name]
                self.assertEqual(bool(operation["security"]), "auth" in mock)
                if "requestBody" in operation:
                    schema = operation["requestBody"]["content"]["application/json"][
                        "schema"
                    ]
                    self.validate_schema(schema, mock["request"])
                for param in operation.get("parameters", []):
                    if param.get("required") or param["name"] in mock.get(
                        param["in"], {}
                    ):
                        value = mock[param["in"]][param["name"]]
                        self.validate_schema(param["schema"], value)
                for example in [mock, *mock.get("alternates", [])]:
                    status = example["status"]
                    self.assertIn(status, (200, 201, 202, 204))
                    response = operation["responses"][str(status)]
                    if "content" in response:
                        self.validate_schema(
                            response["content"]["application/json"]["schema"],
                            example["response"],
                        )
                    else:
                        self.assertNotIn("response", example)

    def test_error_fixtures_match_the_common_error_schema(self):
        errors = SPEC["components"]["responses"]
        self.assertEqual(set(errors), {f"Error{status}" for status in MOCKS["_errors"]})
        for status, example in MOCKS["_errors"].items():
            with self.subTest(status=status):
                schema = errors[f"Error{status}"]["content"]["application/json"][
                    "schema"
                ]
                self.validate_schema(schema, example)

    def test_cycle_history_contract(self):
        operation = SPEC["paths"]["/api/v1/cycles"]["get"]
        self.assertEqual(operation["operationId"], "cycleHistory")
        self.assertEqual(operation["security"], [{"sessionCookie": []}])
        parameters = {param["name"]: param for param in operation["parameters"]}
        self.assertEqual(
            set(parameters), {"limit", "cursor", "from_date", "through_date"}
        )
        for name in ("from_date", "through_date"):
            self.assertEqual(parameters[name]["in"], "query")
            self.assertFalse(parameters[name].get("required", False))
            self.assertEqual(parameters[name]["schema"]["format"], "date")
            self.assertIn("Inclusive", parameters[name]["description"])
            self.validate_schema(parameters[name]["schema"], "2030-02-28")
            with self.assertRaises(ValidationError):
                self.validate_schema(parameters[name]["schema"], "2030-02-30")
            with self.assertRaises(ValidationError):
                self.validate_schema(parameters[name]["schema"], "2030-01-01T00:00:00Z")
        self.assertIn("reversed ranges", operation["description"])
        self.assertIn("Cache-Control: no-store", operation["description"])
        self.assertEqual(parameters["limit"]["schema"]["maximum"], 100)
        self.assertEqual(parameters["cursor"]["schema"]["maxLength"], 512)
        response = operation["responses"]["200"]
        self.assertEqual(
            response["headers"]["Cache-Control"]["schema"]["enum"], ["no-store"]
        )
        self.validate_schema(
            response["headers"]["Cache-Control"]["schema"],
            MOCKS["cycleHistory"]["response_headers"]["Cache-Control"],
        )
        schema = SPEC["components"]["schemas"]["CycleHistory"]
        self.assertEqual(schema["required"], ["items", "next_cursor"])
        self.assertIn({"type": "null"}, schema["properties"]["next_cursor"]["anyOf"])
        period = SPEC["components"]["schemas"]["Period"]
        self.assertIn({"type": "null"}, period["properties"]["end_date"]["anyOf"])
        for status in ("200", "401", "403", "422", "429", "503"):
            with self.subTest(status=status):
                response = operation["responses"][status]
                self.assertTrue(response["headers"]["Cache-Control"]["required"])
                self.assertEqual(
                    response["headers"]["Cache-Control"]["schema"]["enum"],
                    ["no-store"],
                )
                self.validate_schema(
                    response["headers"]["Cache-Control"]["schema"], "no-store"
                )
                if status != "200":
                    shared = SPEC["components"]["responses"][f"Error{status}"]
                    self.assertEqual(response["description"], shared["description"])
                    self.assertEqual(response["content"], shared["content"])
                    for header_name, header in shared.get("headers", {}).items():
                        self.assertEqual(response["headers"][header_name], header)
                if status in ("429", "503"):
                    self.assertIn("Retry-After", response["headers"])


if __name__ == "__main__":
    unittest.main()

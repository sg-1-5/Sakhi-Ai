import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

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
                    schema = operation["requestBody"]["content"]["application/json"]["schema"]
                    self.validate_schema(schema, mock["request"])
                for param in operation.get("parameters", []):
                    if param.get("required"):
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
                schema = errors[f"Error{status}"]["content"]["application/json"]["schema"]
                self.validate_schema(schema, example)


if __name__ == "__main__":
    unittest.main()

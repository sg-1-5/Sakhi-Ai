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
    def test_jointly_approved_runtime_wire_operations(self):
        paths = SPEC["paths"]
        operations = (
            (
                "/internal/v1/platform/authorization/leases/resolve",
                "post",
                "authorization:lease",
            ),
            (
                "/internal/v1/platform/conversations/{conversation_id}",
                "get",
                "chat:read",
            ),
            ("/internal/v1/platform/context", "post", "context:read"),
            ("/internal/v1/platform/citations/validate", "post", "sources:validate"),
        )
        for path, method, scope in operations:
            with self.subTest(path=path):
                operation = paths[path][method]
                self.assertEqual(operation["security"], [{"serviceToken": [scope]}])
                self.assertEqual(
                    operation["responses"]["200"]["headers"]["Cache-Control"]["schema"][
                        "enum"
                    ],
                    ["no-store"],
                )
        schemas = SPEC["components"]["schemas"]
        conversation = paths["/internal/v1/platform/conversations/{conversation_id}"][
            "get"
        ]
        self.assertEqual(
            {
                p["name"]
                for p in conversation["parameters"]
                if p["in"] == "header" and p["required"]
            },
            {"X-Request-ID", "X-Authorization-Lease-ID"},
        )
        self.assertEqual(
            set(schemas["AuthorizationLeaseResolveRequest"]["required"]),
            {"request_id", "delegation_jti", "subject", "conversation_id"},
        )
        self.assertEqual(
            set(schemas["AuthorizedContextRequest"]["required"]),
            {"request_id", "conversation_id", "lease_id"},
        )
        self.assertEqual(
            schemas["CitationEligibilityRequest"]["properties"]["citations"][
                "maxItems"
            ],
            5,
        )

    def validate_schema(self, schema, example):
        # Keep OpenAPI component pointers resolvable from each schema root.
        validator = Draft202012Validator(
            {**schema, "components": SPEC["components"]},
            format_checker=FormatChecker(),
        )
        validator.validate(example)

    def test_each_operation_has_a_schema_valid_fixture(self):
        self.assertEqual(
            set(OPERATIONS),
            set(MOCKS) - {"_errors", "_observation_errors", "_integration"},
        )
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
        self.assertEqual(
            {name for name in errors if name.startswith("Error")},
            {f"Error{status}" for status in MOCKS["_errors"]},
        )
        for status, example in MOCKS["_errors"].items():
            with self.subTest(status=status):
                schema = errors[f"Error{status}"]["content"]["application/json"][
                    "schema"
                ]
                self.validate_schema(schema, example)

        for status, example in MOCKS["_observation_errors"].items():
            response = errors[f"ObservationError{status}"]
            schema = response["content"]["application/json"]["schema"]
            with self.subTest(observation_status=status):
                self.validate_schema(schema, example)
                self.assertEqual(
                    response["headers"]["Cache-Control"]["schema"]["enum"],
                    ["no-store"],
                )
        self.assertEqual(
            MOCKS["_observation_errors"]["410"]["error"]["code"],
            "result_unavailable",
        )

    def test_ratified_shared_ai_contract_remains_runtime_inactive(self):
        schemas = SPEC["components"]["schemas"]
        proposal = MOCKS["_integration"]
        proposal["authorization_lease"] = proposal["authorization_recheck_reply"][
            "authorization_lease"
        ]
        for key, schema_name in (
            ("consent_revision_vector", "ConsentRevisionVector"),
            ("inference_token_budget", "InferenceTokenBudget"),
            ("delegation_header", "DelegationProtectedHeader"),
            ("delegation_claims", "DelegationClaims"),
            ("authorization_recheck", "AuthorizationRecheckRequest"),
            ("authorization_recheck_reply", "AuthorizationRecheckReply"),
            ("authorization_lease", "AuthorizationLeaseBinding"),
            ("authorization_denied_reply", "AuthorizationRecheckReply"),
            ("context_dependency", "BackendContextDependencyRecord"),
            ("conversation_create", "ConversationCreateRequest"),
            ("conversation_record", "ConversationRecord"),
            ("conversation_tombstone", "ConversationTombstone"),
            ("chat_receipt", "ChatReceipt"),
            ("turn_commit", "ConversationTurnCommit"),
            ("turn_receipt", "ConversationTurnReceipt"),
            ("memory_record", "MemoryInterfaceRecord"),
            ("memory_write", "MemoryWriteRequest"),
            ("memory_page", "MemoryInterfacePage"),
            ("conflict_error", "IntegrationError"),
            ("unavailable_error", "IntegrationError"),
            ("purge_request", "PurgeRequest"),
            ("purge_acknowledgement", "PurgeAcknowledgement"),
            ("reminder_request", "ReminderPlanRequest"),
            ("reminder_reply", "ReminderPlanReply"),
            ("reminder_schedule_request", "ReminderScheduleRequest"),
            ("reminder_schedule_receipt", "ReminderScheduleReceipt"),
        ):
            with self.subTest(integration_fixture=key):
                self.validate_schema(schemas[schema_name], proposal[key])

        chat = SPEC["paths"]["/internal/v1/chat/messages"]["post"]
        for status in ("401", "403", "409", "422", "429", "503"):
            response = SPEC["components"]["responses"][f"IntegrationError{status}"]
            self.assertEqual(
                response["content"]["application/json"]["schema"],
                {"$ref": "#/components/schemas/IntegrationError"},
            )
            self.assertEqual(
                response["headers"]["Cache-Control"]["schema"]["enum"],
                ["no-store"],
            )
            if status in ("429", "503"):
                self.assertIn("Retry-After", response["headers"])
        self.assertIn(
            "append_turn",
            chat["x-proposed-integration"]["backend-owned-interfaces"],
        )
        self.assertIn(
            "memory_delete",
            chat["x-proposed-integration"]["backend-owned-interfaces"],
        )
        proposed_ids = {
            "platformConversationCreate",
            "platformAuthorizationRecheck",
            "platformConversationTurnAppend",
            "platformMemoryList",
            "platformMemoryWrite",
            "platformMemoryCorrect",
            "platformMemoryDelete",
            "platformPurge",
            "aiReminderPlan",
            "platformReminderSchedule",
        }
        for operation_id in proposed_ids:
            operation = next(
                op
                for methods in SPEC["paths"].values()
                for op in methods.values()
                if op.get("operationId") == operation_id
            )
            self.assertEqual(
                operation["x-contract-status"],
                "ratified-contract-only-runtime-inactive",
            )
            self.assertEqual(operation["security"][0].keys(), {"serviceToken"})
            for response in operation["responses"].values():
                if "$ref" in response:
                    response = SPEC["components"]["responses"][
                        response["$ref"].rsplit("/", 1)[-1]
                    ]
                self.assertEqual(
                    response["headers"]["Cache-Control"]["schema"]["enum"],
                    ["no-store"],
                )
        self.assertEqual(
            chat["x-proposed-integration"]["status"],
            "ratified-contract-only-runtime-inactive",
        )
        self.assertEqual(
            chat["requestBody"]["content"]["application/json"]["schema"],
            {"$ref": "#/components/schemas/ChatInput"},
        )
        self.assertIn("X-Action-Grant", {p["name"] for p in chat["parameters"]})
        self.assertEqual(
            chat["responses"]["200"]["content"]["application/json"]["schema"],
            {"$ref": "#/components/schemas/InternalChatReply"},
        )
        self.assertIn(
            "no later than conversation absolute expiry",
            chat["x-proposed-integration"]["idempotency-profile"]["receipt_expiry"],
        )
        self.assertEqual(
            SPEC["x-proposed-interface-signatures"]["conversation_turn_commit"][
                "owner"
            ],
            "platform",
        )
        self.assertEqual(
            SPEC["x-proposed-interface-signatures"]["memory_write"]["owner"],
            "platform",
        )
        self.assertEqual(
            schemas["IntegrationConsentScope"]["x-contract-status"],
            "ratified-contract-only-runtime-inactive",
        )
        self.assertIn(
            "conversation_retention", schemas["IntegrationConsentScope"]["enum"]
        )
        synthetic_scopes = {
            "ai_chat",
            "conversation_retention",
            "cycle_history_ai",
            "observation_ai",
        }
        for schema in ("Consent", "ConsentChange"):
            self.assertTrue(
                synthetic_scopes <= set(schemas[schema]["properties"]["scope"]["enum"])
            )
        self.assertIn(
            "joint review", SPEC["paths"]["/api/v1/consents"]["put"]["description"]
        )
        self.assertEqual(schemas["ConsentRevisionVector"]["maxItems"], 7)
        self.assertEqual(schemas["ConsentRevisionVector"]["x-unique-key"], "scope")
        self.assertEqual(len(proposal["consent_revision_vector"]), 7)
        self.assertEqual(chat["x-proposed-integration"]["body-limit-bytes"], 32768)
        token_budget = chat["x-proposed-integration"]["token-budget"]
        self.assertEqual(token_budget["maximum_input_tokens"], 3072)
        self.assertEqual(token_budget["maximum_output_tokens"], 1024)
        self.assertEqual(token_budget["maximum_combined_tokens"], 4096)
        self.assertFalse(token_budget["http_request_bytes_are_tokens"])
        self.assertIn("provider-specific prompt overhead", token_budget["accounting"])
        self.assertIn("without provider inference", token_budget["over_budget"])
        self.validate_schema(
            schemas["IntegrationError"], proposal["context_budget_error"]
        )
        self.assertEqual(
            proposal["context_budget_error"]["error"]["code"],
            "context_budget_exceeded",
        )
        self.assertEqual(
            schemas["DelegationClaims"]["properties"]["body_sha256"]["pattern"],
            "^[0-9a-f]{64}$",
        )
        self.assertEqual(
            schemas["DelegationClaims"]["properties"]["scope"]["const"],
            "chat:run",
        )
        self.assertEqual(
            schemas["DelegationClaims"]["properties"]["purpose"]["const"],
            "ai_chat",
        )
        self.assertEqual(
            schemas["PrivateContextEnvelope"]["properties"]["periods"]["maxItems"],
            12,
        )
        self.assertEqual(
            schemas["PrivateContextEnvelope"]["properties"]["symptoms"]["maxItems"],
            30,
        )
        self.assertEqual(
            schemas["PrivateContextEnvelope"]["properties"]["bleeding"]["maxItems"],
            30,
        )
        for path, methods in SPEC["paths"].items():
            if path.startswith(
                ("/internal/v1/chat/conversations", "/internal/v1/memories")
            ):
                for operation in methods.values():
                    self.assertEqual(
                        operation["x-contract-status"],
                        "legacy-synthetic-ai-interface-not-shared-persistence",
                    )

        self.assertFalse(schemas["DraftInternalChatRequest"]["x-draft-only"])
        self.assertFalse(schemas["DraftInternalChatReply"]["x-draft-only"])
        self.assertFalse(schemas["DraftInternalChatRequest"]["x-runtime-active"])
        self.assertFalse(schemas["DraftInternalChatReply"]["x-runtime-active"])
        self.validate_schema(
            schemas["DraftInternalChatRequest"], proposal["chat_request"]
        )
        self.validate_schema(schemas["DraftInternalChatReply"], proposal["chat_reply"])
        self.validate_schema(
            schemas["PrivateContextEnvelope"], proposal["chat_request"]["context"]
        )
        bad_context = dict(proposal["chat_request"]["context"])
        bad_context["bleeding"] = [
            {
                "date": "2030-03-09",
                "timezone": "Asia/Kolkata",
                "overflow": False,
            }
        ]
        with self.assertRaises(ValidationError):
            self.validate_schema(schemas["PrivateContextEnvelope"], bad_context)
        oversized = dict(proposal["chat_request"]["context"])
        oversized["periods"] = oversized["periods"] * 13
        with self.assertRaises(ValidationError):
            self.validate_schema(schemas["PrivateContextEnvelope"], oversized)
        invalid_count = {
            "date": "2030-03-09",
            "timezone": "Asia/Kolkata",
            "product_type": "other",
            "product_change_count": 1,
            "window_start": "2030-03-09T09:00:00+05:30",
            "observation_minutes": 60,
            "window_complete": True,
        }
        with self.assertRaises(ValidationError):
            self.validate_schema(schemas["BleedingContext"], invalid_count)

        vector = proposal["consent_revision_vector"]
        with self.assertRaises(ValidationError):
            self.validate_schema(
                schemas["ConsentRevisionVector"], [vector[0], vector[0]]
            )
        conflicting_scope_vector = [vector[0], {**vector[0], "revision": 3}]
        with self.assertRaises(ValidationError):
            self.validate_schema(
                schemas["ConsentRevisionVector"], conflicting_scope_vector
            )
        claims = dict(proposal["delegation_claims"])
        claims["body_sha256"] = "synthetic"
        with self.assertRaises(ValidationError):
            self.validate_schema(schemas["DelegationClaims"], claims)
        missing_conversation_binding = dict(proposal["delegation_claims"])
        missing_conversation_binding.pop("conversation_id")
        with self.assertRaises(ValidationError):
            self.validate_schema(
                schemas["DelegationClaims"], missing_conversation_binding
            )
        self.assertEqual(
            set(schemas["AuthorizationLeaseBinding"]["required"]),
            {
                "lease_id",
                "delegation_jti",
                "request_id",
                "subject",
                "conversation_id",
                "purpose",
                "consent",
                "expires_at",
            },
        )
        self.assertFalse(schemas["BackendContextDependencyRecord"]["x-wire-schema"])
        self.assertEqual(
            SPEC["x-shared-ai-integration-status"],
            "ratified-contract-only-runtime-inactive",
        )
        self.assertEqual(schemas["PurgeRequest"]["properties"]["scopes"]["maxItems"], 7)
        self.assertIn("24-hour", schemas["PurgeAcknowledgement"]["description"])
        self.assertIn("35 days", schemas["PurgeAcknowledgement"]["description"])
        self.assertIn(
            "mutually authenticated TLS", chat["x-proposed-integration"]["transport"]
        )
        self.assertIn(
            "same per-subject backend lock",
            chat["x-proposed-integration"]["authorization-boundary"],
        )
        self.assertEqual(
            OPERATIONS["aiChat"]["requestBody"]["content"]["application/json"][
                "schema"
            ],
            {"$ref": "#/components/schemas/ChatInput"},
        )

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

    def test_observation_contract(self):
        for path, kind in (("symptoms", "Symptom"), ("bleeding", "Bleeding")):
            with self.subTest(kind=kind):
                collection = SPEC["paths"][f"/api/v1/{path}"]
                identifier = "symptom_id" if kind == "Symptom" else "bleeding_id"
                detail = SPEC["paths"][f"/api/v1/{path}/{{{identifier}}}"]
                self.assertEqual(set(collection), {"post", "get"})
                self.assertEqual(set(detail), {"get", "put", "delete"})
                for method, operation in [*collection.items(), *detail.items()]:
                    fixture = MOCKS[operation["operationId"]]
                    self.assertEqual(
                        fixture["response_headers"]["Cache-Control"], "no-store"
                    )
                    self.assertEqual(
                        operation["security"],
                        [{"sessionCookie": [], "csrf": []}]
                        if method in {"post", "put", "delete"}
                        else [{"sessionCookie": []}],
                    )
                    for status, response in operation["responses"].items():
                        if "$ref" in response:
                            response = SPEC["components"]["responses"][
                                response["$ref"].rsplit("/", 1)[-1]
                            ]
                        with self.subTest(method=method, status=status):
                            self.assertEqual(
                                response["headers"]["Cache-Control"]["schema"]["enum"],
                                ["no-store"],
                            )
                            self.assertTrue(
                                response["headers"]["Cache-Control"]["required"]
                            )
                            if status in {"429", "503"}:
                                self.assertIn("Retry-After", response["headers"])
                query = {p["name"] for p in collection["get"]["parameters"]}
                self.assertEqual(
                    query, {"from_date", "through_date", "limit", "cursor"}
                )
                for method, operation in (
                    ("post", collection["post"]),
                    ("put", detail["put"]),
                    ("delete", detail["delete"]),
                ):
                    self.assertIn(
                        "Idempotency-Key", {p["name"] for p in operation["parameters"]}
                    )
                    self.assertEqual(
                        operation["x-observation-receipt-lifetime-seconds"], 604800
                    )
                    self.assertIn("410", operation["responses"])
                    self.assertIn(
                        "keyed non-reversible request fingerprint",
                        operation["description"],
                    )
                    self.assertIn("After receipt expiry", operation["description"])
                    self.assertIn(
                        "immediately before the atomic transaction commits",
                        operation["description"],
                    )
                    self.assertIn(
                        "commit latency can shorten", operation["description"]
                    )
                self.assertIn(
                    "If-Match", {p["name"] for p in detail["delete"]["parameters"]}
                )
                self.assertIn(
                    "revision", SPEC["components"]["schemas"][kind]["required"]
                )
                self.assertIn(
                    "expected_revision",
                    SPEC["components"]["schemas"][kind + "Correction"]["required"],
                )

        schemas = SPEC["components"]["schemas"]
        for path in ("/internal/v1/symptoms", "/internal/v1/bleeding"):
            operation = SPEC["paths"][path]["post"]
            self.assertEqual(
                MOCKS[operation["operationId"]]["response_headers"]["Cache-Control"],
                "no-store",
            )
            for response in operation["responses"].values():
                if "$ref" in response:
                    response = SPEC["components"]["responses"][
                        response["$ref"].rsplit("/", 1)[-1]
                    ]
                self.assertEqual(
                    response["headers"]["Cache-Control"]["schema"]["enum"],
                    ["no-store"],
                )
        symptom = schemas["SymptomInput"]
        self.assertNotIn("note", symptom["properties"])
        self.assertNotIn("note", schemas["SymptomCorrection"]["properties"])
        self.assertIn("multiple entries", schemas["SymptomHistory"]["description"])
        valid_symptom = {
            "date": "2020-03-09",
            "timezone": "Asia/Kolkata",
            "kind": "pain",
            "severity": 0,
        }
        self.validate_schema(symptom, valid_symptom)
        self.validate_schema(
            symptom, {k: v for k, v in valid_symptom.items() if k != "severity"}
        )
        for invalid in (True, "0", 0.5, 11):
            with self.subTest(severity=invalid), self.assertRaises(ValidationError):
                self.validate_schema(symptom, {**valid_symptom, "severity": invalid})
        for invalid in ("2020-03-09T00:00:00Z", 1583712000, "2020-02-30"):
            with self.subTest(date=invalid), self.assertRaises(ValidationError):
                self.validate_schema(symptom, {**valid_symptom, "date": invalid})

        bleeding = schemas["BleedingInput"]
        base = {"date": "2020-03-09", "timezone": "Asia/Kolkata"}
        self.validate_schema(bleeding, {**base, "flow": "unknown"})
        self.validate_schema(bleeding, {**base, "flow": "light"})
        self.validate_schema(
            bleeding,
            {
                **base,
                "flow": "light",
                "window_start": "2020-03-09T09:00:00+05:30",
                "observation_minutes": 30,
                "window_complete": False,
            },
        )
        self.assertIn(
            "mixed or unclassified use cannot produce a comparable count",
            bleeding["properties"]["product_type"]["description"],
        )
        window = {
            "window_start": "2020-03-09T23:30:00+05:30",
            "observation_minutes": 90,
            "window_complete": True,
        }
        self.validate_schema(bleeding, {**base, **window, "overflow": False})
        self.validate_schema(bleeding, {**base, **window, "overflow": True})
        self.validate_schema(bleeding, {**base, **window, "leakage_count": 0})
        self.validate_schema(
            bleeding,
            {**base, **window, "product_type": "pad", "product_change_count": 0},
        )
        for invalid in (
            base,
            {**base, "leakage_count": 1},
            {**base, "product_change_count": 1, **window},
            {**base, "overflow": False},
            {**base, **window, "overflow": False, "window_complete": False},
            {**base, **window, "leakage_count": 0, "window_complete": False},
            {**base, **window, "leakage_count": 0, "window_complete": "true"},
            {**base, **window, "leakage_count": 0, "window_complete": 1},
            {**base, **window, "product_type": "other", "product_change_count": 1},
            {**base, **window, "overflow": False, "observation_minutes": 0},
            {
                **base,
                **window,
                "overflow": False,
                "window_start": "2020-03-09T09:00:00",
            },
            {**base, "flow": "light", "window_start": window["window_start"]},
            {
                **base,
                "flow": "light",
                "observation_minutes": 0,
                "window_start": window["window_start"],
            },
            {**base, "overflow": 0},
            {**base, **window, "leakage_count": True},
            {
                **base,
                "flow": "light",
                "window_start": "2020-03-09T09:00:00",
                "observation_minutes": 30,
            },
        ):
            with self.subTest(bleeding=invalid), self.assertRaises(ValidationError):
                self.validate_schema(bleeding, invalid)
        correction = {**base, "flow": "light", "expected_revision": 1}
        self.validate_schema(schemas["BleedingCorrection"], correction)
        for name in ("BleedingInput", "BleedingCorrection", "BleedingObservation"):
            candidate = {**base, **window, "overflow": False}
            if name == "BleedingCorrection":
                candidate["expected_revision"] = 1
            if name == "BleedingObservation":
                candidate["period_id"] = None
            with self.subTest(schema=name):
                self.validate_schema(schemas[name], candidate)
                with self.assertRaises(ValidationError):
                    self.validate_schema(
                        schemas[name],
                        {k: v for k, v in candidate.items() if k != "window_complete"},
                    )
        for invalid in (True, "1", 1.5):
            with self.subTest(revision=invalid), self.assertRaises(ValidationError):
                self.validate_schema(
                    schemas["BleedingCorrection"],
                    {**correction, "expected_revision": invalid},
                )


if __name__ == "__main__":
    unittest.main()

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("smoke", ROOT / "scripts/smoke.py")
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


class LabContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resources = json.loads((ROOT / "k8s/stack.json").read_text())["items"]

    def test_services_resolve_deployments_without_external_exposure(self):
        deployments = {
            item["metadata"]["name"]: item
            for item in self.resources
            if item["kind"] == "Deployment"
        }
        self.assertEqual(set(deployments), {"elasticsearch", "logstash", "kibana"})
        for service in (item for item in self.resources if item["kind"] == "Service"):
            self.assertEqual(service["spec"]["type"], "ClusterIP")
            pod = deployments[service["metadata"]["name"]]["spec"]["template"]
            self.assertEqual(service["spec"]["selector"], pod["metadata"]["labels"])
            port_names = {
                port["name"] for port in pod["spec"]["containers"][0]["ports"]
            }
            self.assertTrue(
                all(
                    port["targetPort"] in port_names
                    for port in service["spec"]["ports"]
                )
            )

    def test_resources_are_bounded_nonprivileged_and_ephemeral(self):
        self.assertFalse(
            any(
                item["kind"]
                in (
                    "Ingress",
                    "PersistentVolume",
                    "PersistentVolumeClaim",
                    "ClusterRoleBinding",
                )
                for item in self.resources
            )
        )
        for item in self.resources:
            if item["kind"] != "Deployment":
                continue
            pod = item["spec"]["template"]["spec"]
            self.assertFalse(pod["automountServiceAccountToken"])
            self.assertTrue(pod["securityContext"]["runAsNonRoot"])
            for container in pod["containers"]:
                self.assertRegex(container["image"], r":9\.6\.0@sha256:[0-9a-f]{64}$")
                self.assertFalse(
                    container["securityContext"]["allowPrivilegeEscalation"]
                )
                self.assertIn("memory", container["resources"]["limits"])
                self.assertIn("startupProbe", container)

    def test_index_template_matches_success_and_redacted_rejection_contract(self):
        template = json.loads((ROOT / "config/index-template.json").read_text())
        self.assertEqual(template["index_patterns"], ["elk-lab-*"])
        self.assertEqual(template["template"]["settings"]["number_of_replicas"], 0)
        mappings = template["template"]["mappings"]
        self.assertEqual(mappings["dynamic"], "strict")
        self.assertEqual(mappings["properties"]["event_id"]["type"], "keyword")
        self.assertEqual(
            mappings["properties"]["error"]["properties"]["code"]["type"], "keyword"
        )

    def test_rejection_field_contract_and_privacy(self):
        template = json.loads((ROOT / "config/index-template.json").read_text())
        fields = template["template"]["mappings"]["properties"]["error"]["properties"]
        self.assertEqual(fields["field"], {"type": "keyword"})
        for field in ("json", "object", "event_id", "service", "message", "level"):
            code = "invalid_json" if field == "json" else "invalid_event"
            self.assertEqual(
                smoke.rejection_field({"error": {"code": code, "field": field}}), field
            )
        valid = {"code": "invalid_event", "field": "service"}
        for source in (
            {"error": valid, "payload": "private"},
            {"error": {**valid, "value": "private"}},
            {"error": {**valid, "field": "private"}},
            {"error": {**valid, "field": "json"}},
            {"error": {"code": "invalid_event"}},
            {},
        ):
            with self.assertRaises(ValueError) as caught:
                smoke.rejection_field(source)
            self.assertNotIn("private", str(caught.exception))

    def test_smoke_refuses_an_ambient_or_nonlab_context(self):
        for context in (
            "",
            "production",
            "kind-main",
            "kind-elk-lab;touch x",
            "kind-elk-lab/other",
        ):
            with (
                self.subTest(context=context),
                self.assertRaises(ValueError),
                smoke.forwards(context),
            ):
                self.fail("Invalid context reached a subprocess")

    def test_example_is_a_complete_coherent_event(self):
        example = json.loads((ROOT / "examples/event.json").read_text())
        self.assertEqual(set(example), {"event_id", "service", "level", "message"})
        self.assertIn(example["level"], ("info", "warn", "error"))


if __name__ == "__main__":
    unittest.main()

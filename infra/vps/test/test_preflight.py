"""One test per preflight rule. Standard library only: python3 -m unittest discover -s infra/vps/test"""

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

VPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(VPS))
import preflight  # noqa: E402

COMPOSE_TEXT = "a: ${DB_PASSWORD}\nb: ${TRADING_MODE:-PAPER}\nc: ${POSTGRES_IMAGE}\n"
GOOD_ENV = {"DB_PASSWORD": "s3cret", "POSTGRES_IMAGE": "postgres:18", "SHADOW_MODEL": "disabled"}


def config():
    own = {n: {"image": f"vajra/{n}:1.2.3", "build": {}, "environment": {}} for n in preflight.OWN_SERVICES}
    own["core-service"]["environment"] = {
        "TRADING_MODE": "PAPER",
        "DELTA_TESTNET_API_KEY": "",
        "DELTA_TESTNET_API_SECRET": "",
    }
    own["signal-service"]["environment"] = {"TRADING_MODE": "PAPER", "SHADOW_MODEL": "disabled"}
    own["gateway-bff"]["environment"] = {
        "GATEWAY_UI_ORIGIN": "https://vps.example.ts.net",
        "GATEWAY_COOKIE_SECURE": "true",
    }
    own["ui"]["ports"] = [{"host_ip": "127.0.0.1", "published": "8088", "target": 8080}]
    return {"services": {"postgres": {"image": "postgres:18"}, **own}}


class EnvTest(unittest.TestCase):
    def check(self, mode=0o600, **changes):
        env = {**GOOD_ENV, **changes}
        return preflight.check_env({k: v for k, v in env.items() if v is not None}, mode, COMPOSE_TEXT)

    def test_good(self):
        self.assertEqual(self.check(), [])

    def test_mode_must_be_600(self):
        self.assertIn("600", self.check(mode=0o644)[0])

    def test_missing_or_empty_required_variable(self):
        for value in (None, ""):
            problems = self.check(DB_PASSWORD=value)
            self.assertEqual(len(problems), 1)
            self.assertIn("DB_PASSWORD", problems[0])

    def test_variable_with_a_default_is_optional(self):
        self.assertNotIn("TRADING_MODE", GOOD_ENV)
        self.assertEqual(self.check(), [])

    def test_placeholder_is_refused_without_printing_it(self):
        problems = self.check(DB_PASSWORD="change-me-core")
        self.assertIn("DB_PASSWORD", problems[0])
        self.assertNotIn("change-me-core", problems[0])

    def test_shadow_model_must_be_explicit(self):
        self.assertIn("SHADOW_MODEL", self.check(SHADOW_MODEL=None)[0])


class ConfigTest(unittest.TestCase):
    def check(self, service=None, env=None, **changes):
        cfg = config()
        if service:
            cfg["services"][service]["environment"].update(env or {})
            cfg["services"][service].update(changes)
        return preflight.check_config(cfg, "1.2.3")

    def refused(self, word, *args, **kwargs):
        problems = self.check(*args, **kwargs)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(word, problems[0])

    def test_good(self):
        self.assertEqual(self.check(), [])

    def test_only_paper(self):
        for service in ("core-service", "signal-service"):
            self.refused("TRADING_MODE", service, {"TRADING_MODE": "DELTA_TESTNET"})

    def test_no_delta_keys_and_never_printed(self):
        for name in ("DELTA_TESTNET_API_KEY", "DELTA_TESTNET_API_SECRET"):
            self.refused(name, "core-service", {name: "abc123"})
            self.assertNotIn("abc123", self.check("core-service", {name: "abc123"})[0])

    def test_ui_origin_must_be_https(self):
        for origin in ("http://localhost:8088", "", "https://"):
            self.refused("GATEWAY_UI_ORIGIN", "gateway-bff", {"GATEWAY_UI_ORIGIN": origin})

    def test_ui_origin_trailing_slash(self):
        self.refused("GATEWAY_UI_ORIGIN", "gateway-bff", {"GATEWAY_UI_ORIGIN": "https://vps.example.ts.net/"})

    def test_cookie_must_be_secure(self):
        self.refused("GATEWAY_COOKIE_SECURE", "gateway-bff", {"GATEWAY_COOKIE_SECURE": "false"})

    def test_second_published_port(self):
        port = {"host_ip": "127.0.0.1", "published": "5432", "target": 5432}
        self.refused("port", "core-service", ports=[port])

    def test_public_or_unbound_ui_port(self):
        for port in ({"host_ip": "0.0.0.0", "published": "8088"}, {"published": "8088"}):
            self.refused("port", "ui", ports=[port])

    def test_own_image_must_be_this_version(self):
        self.refused("ui", "ui", image="vajra/ui:dev")


class ShadowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / "model.skops").write_bytes(b"model")
        self.manifest(hashlib.sha256(b"model").hexdigest())

    def manifest(self, sha):
        (self.dir / "manifest.json").write_text(json.dumps({"version": 3, "model_sha256": sha}))

    def check(self, env, source=None):
        cfg = copy.deepcopy(config())
        cfg["services"]["signal-service"]["environment"].update(env)
        cfg["services"]["signal-service"]["volumes"] = [{"source": source or str(self.dir), "target": "/models/shadow"}]
        return preflight.check_shadow(cfg)

    def test_disabled_needs_no_bundle(self):
        self.assertEqual(self.check({"SHADOW_MODEL": "disabled"}, "/nope"), [])

    def test_enabled_with_a_good_bundle(self):
        self.assertEqual(self.check({"SHADOW_MODEL": "enabled"}), [])

    def test_unknown_value(self):
        self.assertIn("SHADOW_MODEL", self.check({"SHADOW_MODEL": "true"})[0])

    def test_missing_bundle(self):
        self.assertIn("manifest", self.check({"SHADOW_MODEL": "enabled"}, "/nope")[0])

    def test_wrong_hash(self):
        self.manifest("0" * 64)
        self.assertIn("hash", self.check({"SHADOW_MODEL": "enabled"})[0])


class MachineTest(unittest.TestCase):
    def check(self, **changes):
        facts = dict(arch="x86_64", platform="linux/amd64", free_disk_mb=20000, available_mb=2500,
                     vajra_used_mb=0, swap_mb=2047, port_free=True, port_ours=False)  # fmt: skip
        return preflight.check_machine(preflight.Facts(**{**facts, **changes}))

    def refused(self, word, **changes):
        problems = self.check(**changes)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(word, problems[0])

    def test_good(self):
        self.assertEqual(self.check(), [])

    def test_architecture(self):
        self.refused("architecture", arch="aarch64")
        self.assertEqual(self.check(arch="aarch64", platform="linux/arm64"), [])

    def test_disk(self):
        self.refused("disk", free_disk_mb=10239)

    def test_memory_counts_what_vajra_already_uses(self):
        self.assertEqual(self.check(available_mb=700, vajra_used_mb=1300), [])
        self.refused("memory", available_mb=600, vajra_used_mb=1299)

    def test_swap(self):
        self.refused("swap", swap_mb=1899)

    def test_port(self):
        self.refused("port", port_free=False)
        self.assertEqual(self.check(port_free=False, port_ours=True), [])


class ParseTest(unittest.TestCase):
    def test_env_file(self):
        text = "# c\nA=1\n\nHASH='$2a$12$x=y'\nexport B=\"two\"\nEMPTY=\n"
        self.assertEqual(preflight.parse_env(text), {"A": "1", "HASH": "$2a$12$x=y", "B": "two", "EMPTY": ""})

    def test_sizes(self):
        self.assertEqual(preflight.to_mib("512KiB"), 0)
        self.assertEqual(preflight.to_mib("123.4MiB"), 123)
        self.assertEqual(preflight.to_mib("1.5GiB"), 1536)


class BackupAgeTest(unittest.TestCase):
    def age(self, *hours_and_names):
        with tempfile.TemporaryDirectory() as tmp:
            for hours, name in hours_and_names:
                path = Path(tmp) / name
                path.write_text("x")
                os.utime(path, (1_000_000 - hours * 3600,) * 2)
            return preflight.last_backup(Path(tmp), now=1_000_000)

    def test_newest_dump_counts(self):
        self.assertEqual(self.age((30, "daily-a.dump"), (5, "pre-b.dump"), (1, "failed-1.0.0.log")), "5 h ago")

    def test_none(self):
        self.assertEqual(self.age(), "none")
        self.assertEqual(preflight.last_backup(Path("/nope"), now=0), "none")


class NewEnvTest(unittest.TestCase):
    """new-env.sh must write a file that preflight accepts for the real compose.yaml."""

    HASH = "$2a$12$" + "a" * 53

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env_file = Path(self.tmp.name) / ".env"

    def run_script(self, *answers):
        return subprocess.run(
            [str(VPS / "new-env.sh")],
            input="\n".join(answers) + "\n",
            env={**os.environ, "VAJRA_HOME": self.tmp.name},
            capture_output=True,
            text=True,
        )

    def test_passes_preflight(self):
        done = self.run_script("pranshu", self.HASH, "vps.tail1234.ts.net")
        self.assertEqual(done.returncode, 0, done.stderr)
        env = preflight.parse_env(self.env_file.read_text())
        images = {name: "x" for name in ("POSTGRES_IMAGE", "KAFKA_IMAGE", "REDIS_IMAGE")}  # from versions.env
        compose_text = (VPS.parent / "compose/compose.yaml").read_text()
        mode = self.env_file.stat().st_mode & 0o777
        self.assertEqual(preflight.check_env({**env, **images}, mode, compose_text), [])
        self.assertEqual(env["GATEWAY_UI_ORIGIN"], "https://vps.tail1234.ts.net:8443")
        self.assertEqual(env["GATEWAY_ADMIN_PASSWORD_HASH"], self.HASH)
        secrets = [value for name, value in env.items() if name.endswith(("_PASSWORD", "_TOKEN")) and value]
        self.assertEqual(len(set(secrets)), 8)
        self.assertFalse([value for value in secrets if value in done.stdout + done.stderr])

    def test_never_overwrites(self):
        self.env_file.write_text("keep")
        self.assertNotEqual(self.run_script("pranshu", self.HASH, "vps.tail1234.ts.net").returncode, 0)
        self.assertEqual(self.env_file.read_text(), "keep")

    def test_bad_answers_write_nothing(self):
        good = ["pranshu", self.HASH, "vps.tail1234.ts.net"]
        for index, bad in (
            (0, ""),
            (0, "a b"),
            (1, "my-plain-password"),
            (2, "https://vps.tail1234.ts.net"),
            (2, "vps"),
        ):
            answers = [bad if i == index else value for i, value in enumerate(good)]
            self.assertNotEqual(self.run_script(*answers).returncode, 0, bad)
            self.assertFalse(self.env_file.exists())


if __name__ == "__main__":
    unittest.main()

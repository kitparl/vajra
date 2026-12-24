#!/usr/bin/env python3
"""Read-only checks before a deploy (0045). Prints every problem, never a secret value; exits 1 if there is one.

Usage: preflight.py <release-dir> --home /opt/vajra

Settings are judged as compose resolves them, because a variable exported in the shell beats .env.
Standard library only: the VPS has no virtualenv.
"""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

OWN_SERVICES = ("core-service", "risk-service", "gateway-bff", "signal-service", "ui")
MIN_DISK_MB = 10 * 1024
MIN_MEMORY_MB = 1900
MIN_SWAP_MB = 1900  # a 2 GB swap file shows slightly less
ARCHITECTURES = {"x86_64": "linux/amd64", "aarch64": "linux/arm64"}


@dataclass(frozen=True)
class Facts:
    arch: str
    platform: str
    free_disk_mb: int
    available_mb: int
    vajra_used_mb: int
    swap_mb: int
    port_free: bool
    port_ours: bool


def parse_env(text: str) -> dict[str, str]:
    env = {}
    for line in text.splitlines():
        line = line.strip().removeprefix("export ")
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        env[name.strip()] = value
    return env


def to_mib(size: str) -> int:
    match = re.fullmatch(r"([\d.]+)\s*([KMG]?)i?B", size.strip())
    if not match:
        raise ValueError(f"unknown size {size!r}")
    return int(float(match[1]) * {"": 1 / 1048576, "K": 1 / 1024, "M": 1, "G": 1024}[match[2]])


def check_env(env: dict[str, str], mode: int, compose_text: str) -> list[str]:
    problems = []
    if mode != 0o600:
        problems.append(f"env: .env must have mode 600, it has {mode:o}")
    # compose only warns about a ${NAME} without a default and then starts with an empty value
    for name in sorted(set(re.findall(r"(?<!\$)\$\{([A-Z0-9_]+)\}", compose_text))):
        if not env.get(name):
            problems.append(f"env: {name} is missing or empty")
    for name, value in sorted(env.items()):
        if "change-me" in value:
            problems.append(f"env: {name} still has the change-me placeholder")
    if not env.get("SHADOW_MODEL"):
        problems.append("env: SHADOW_MODEL must be set explicitly to enabled or disabled")
    return problems


def _environment(config: dict, service: str) -> dict:
    return config["services"][service].get("environment") or {}


def check_config(config: dict, version: str) -> list[str]:
    problems = []
    for service in ("core-service", "signal-service"):
        if _environment(config, service).get("TRADING_MODE") != "PAPER":
            problems.append(f"config: {service} TRADING_MODE must be PAPER")
    for name in ("DELTA_TESTNET_API_KEY", "DELTA_TESTNET_API_SECRET"):
        if _environment(config, "core-service").get(name):
            problems.append(f"config: {name} must be empty on the VPS")
    gateway = _environment(config, "gateway-bff")
    origin = gateway.get("GATEWAY_UI_ORIGIN") or ""
    parts = urlsplit(origin)
    if parts.scheme != "https" or not parts.netloc or origin != f"https://{parts.netloc}":
        problems.append("config: GATEWAY_UI_ORIGIN must be https://<host>, without a trailing slash")
    if gateway.get("GATEWAY_COOKIE_SECURE") != "true":
        problems.append("config: GATEWAY_COOKIE_SECURE must be true")
    published = [
        (name, port.get("host_ip")) for name, svc in config["services"].items() for port in svc.get("ports", [])
    ]
    if published != [("ui", "127.0.0.1")]:
        problems.append(f"config: the only published port must be ui on 127.0.0.1, found {published}")
    for service in OWN_SERVICES:
        image = config["services"][service].get("image")
        if image != f"vajra/{service}:{version}":
            problems.append(f"config: {service} image is {image}, expected version {version}")
    return problems


def check_shadow(config: dict) -> list[str]:
    enabled = _environment(config, "signal-service").get("SHADOW_MODEL")
    if enabled == "disabled":
        return []
    if enabled != "enabled":
        return ["shadow: SHADOW_MODEL must be enabled or disabled"]
    volumes = config["services"]["signal-service"].get("volumes", [])
    folder = Path(next(v["source"] for v in volumes if v["target"] == "/models/shadow"))
    try:
        expected = json.loads((folder / "manifest.json").read_text())["model_sha256"]
        actual = hashlib.sha256((folder / "model.skops").read_bytes()).hexdigest()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [f"shadow: manifest or model in {folder} is missing or unreadable ({type(exc).__name__})"]
    return [] if actual == expected else [f"shadow: the model hash in {folder} does not match its manifest"]


def check_machine(facts: Facts) -> list[str]:
    problems = []
    if ARCHITECTURES.get(facts.arch) != facts.platform:
        problems.append(f"machine: architecture is {facts.arch}, the images are {facts.platform}")
    if facts.free_disk_mb < MIN_DISK_MB:
        problems.append(f"machine: {facts.free_disk_mb} MB of free disk, need {MIN_DISK_MB}")
    # what Vajra uses now is released again by the deploy
    room = facts.available_mb + facts.vajra_used_mb
    if room < MIN_MEMORY_MB:
        problems.append(f"machine: {room} MB of memory for Vajra, need {MIN_MEMORY_MB}")
    if facts.swap_mb < MIN_SWAP_MB:
        problems.append(f"machine: {facts.swap_mb} MB of swap, need {MIN_SWAP_MB}")
    if not facts.port_free and not facts.port_ours:
        problems.append("machine: the ui port is used by another program")
    return problems


def last_backup(folder: Path, now: float) -> str:
    times = [path.stat().st_mtime for path in folder.glob("*.dump")]
    return f"{int((now - max(times)) // 3600)} h ago" if times else "none"


def _run(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(command[:3])} failed: {done.stderr.strip()[-300:]}")
    return done.stdout


def resolved_config(compose_file: Path, env_file: Path, versions_file: Path) -> dict:
    env_files = ["--env-file", str(env_file), "--env-file", str(versions_file)]
    done = subprocess.run(
        ["docker", "compose", "-f", str(compose_file), *env_files, "config", "--format", "json"],
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        # not printing compose's own message: it can quote a line of .env
        raise RuntimeError("docker compose cannot read .env or compose.yaml")
    return json.loads(done.stdout)


def _port_free(port: int) -> bool:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def collect_facts(config: dict, home: Path, target_platform: str) -> Facts:
    memory = dict(re.findall(r"^(\w+):\s+(\d+) kB", Path("/proc/meminfo").read_text(), re.M))
    project = f"label=com.docker.compose.project={config['name']}"
    ids = _run("docker", "ps", "-q", "--filter", project).split()
    usage = _run("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", *ids).splitlines() if ids else []
    port = int(config["services"]["ui"]["ports"][0]["published"])
    ours = _run("docker", "ps", "-q", "--filter", project, "--filter", f"publish={port}").strip()
    return Facts(
        arch=platform.machine(),
        platform=target_platform,
        free_disk_mb=shutil.disk_usage(home).free // 1048576,
        available_mb=int(memory["MemAvailable"]) // 1024,
        vajra_used_mb=sum(to_mib(line.split("/")[0]) for line in usage),
        swap_mb=int(memory["SwapTotal"]) // 1024,
        port_free=_port_free(port),
        port_ours=bool(ours),
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("release", type=Path)
    parser.add_argument("--home", type=Path, default=Path("/opt/vajra"))
    args = parser.parse_args()
    env_file, versions_file = args.home / ".env", args.release / "versions.env"
    compose_file = args.release / "infra/compose/compose.yaml"
    try:
        versions = parse_env(versions_file.read_text())
        env = {**parse_env(env_file.read_text()), **versions}
        problems = check_env(env, stat.S_IMODE(os.stat(env_file).st_mode), compose_file.read_text())
        config = resolved_config(compose_file, env_file, versions_file)
        config_problems = check_config(config, versions["VAJRA_VERSION"])
        problems += config_problems + check_shadow(config)
        if not any("published port" in p for p in config_problems):
            problems += check_machine(collect_facts(config, args.home, versions["PLATFORM"]))
    except (OSError, RuntimeError, KeyError, ValueError) as exc:
        print(f"FAIL preflight could not finish: {type(exc).__name__}: {exc}")
        return 1
    print(f"last backup: {last_backup(args.home / 'backups', time.time())}")
    for problem in problems:
        print(f"FAIL {problem}")
    if not problems:
        print(f"OK: preflight for {versions['VAJRA_VERSION']}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

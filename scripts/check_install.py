"""Exercise a disposable Compose project without existing claims or credentials."""

import json
import os
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = [os.environ["COMPOSE_BIN"]] if "COMPOSE_BIN" in os.environ else ["docker", "compose"]


def check(directory):
    project = "starr-test-" + secrets.token_hex(6)
    files = (
        subprocess.check_output(
            [
                "git",
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
                "--",
                "backend",
                "frontend",
                "docker-compose.yml",
                ".env.example",
            ],
            cwd=ROOT,
        )
        .decode()
        .split("\0")
    )
    for name in filter(None, files):
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    # Bind mounts need a path on the host. This installation has no policy pack.
    (directory / "data/policies").mkdir(parents=True)
    env = (
        (directory / ".env.example")
        .read_text()
        .replace("replace-with-local-password", secrets.token_hex(24))
    )
    (directory / ".env").write_text(env)
    settings = {
        key: value
        for key, value in os.environ.items()
        if key in {"PATH", "HOME", "USER", "XDG_RUNTIME_DIR", "SSH_AUTH_SOCK"}
        or key.startswith("DOCKER_")
    }
    settings.update(
        API_PORT="0", WORKBENCH_PORT="0", GEMINI_KEY="", SOAP_USERNAME="", SOAP_PASSWORD=""
    )

    def compose(*args, capture=False, source=None):
        return subprocess.run(
            [*COMPOSE, "-p", project, *args],
            cwd=directory,
            env=settings,
            input=source,
            text=True,
            check=True,
            stdout=subprocess.PIPE if capture else None,
        ).stdout

    def verify_ui():
        address = compose("port", "frontend", "8080", capture=True).strip()
        assert address.startswith("127.0.0.1:")
        with urlopen("http://" + address + "/", timeout=10) as response:
            assert b"/assets/" in response.read()
        with urlopen("http://" + address + "/health", timeout=10) as response:
            assert json.load(response)["status"] == "healthy"

    try:
        compose("up", "--build", "-d", "--wait", "--wait-timeout", "120")
        verify_ui()
        compose(
            "exec",
            "-T",
            "worker",
            "python",
            "-",
            source=(ROOT / "scripts/check_packet.py").read_text(),
        )
        compose("down")
        compose("up", "-d", "--wait", "--wait-timeout", "120")
        verify_ui()
        compose(
            "exec",
            "-T",
            "api",
            "python",
            "-c",
            "import httpx; assert httpx.get('http://frontend:8080/api/claims/INSTALL').json()['status']=='ready'",
        )
        print("Clean installation and volume persistence passed.")
        policies = ROOT / "data/policies"
        names = [f"{plan}_policy_wording.pdf" for plan in ("family", "smart", "senior")]
        if not any((policies / name).exists() for name in names):
            print("No policy pack installed. Full backend regression suite was not run.")
            return
        for name in names:
            shutil.copyfile(policies / name, directory / "data/policies" / name)
        print("Running full regression suite with the three synthetic policy PDFs.")
        compose(
            "exec",
            "-T",
            "-e",
            "TEST_POSTGRES=1",
            "api",
            "python",
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
        )
    finally:
        compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without Python optimization so checks remain enabled.")
    (ROOT / ".tools").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tools") as scratch:
        check(Path(scratch))

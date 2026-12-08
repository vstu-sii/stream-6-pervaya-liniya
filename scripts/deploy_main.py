"""Install the checked image from main on the computer running the Compose app."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from zipfile import BadZipFile, ZipFile


REPOSITORY = "vstu-sii/stream-6-pervaya-liniya"
IMAGE = "pervaya-liniya-release"
REVISION_LABEL = "org.opencontainers.image.revision"
ARCHIVE_NAME = "image.tar.gz"
SHA = re.compile(r"[0-9a-f]{40}")
PROJECT_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")


class HTTPSRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise URLError("GitHub redirected the download outside HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class GitHub:
    def __init__(self, token):
        self.token = token
        self.opener = build_opener(HTTPSRedirects())

    def open(self, path):
        request = Request(f"https://api.github.com/repos/{REPOSITORY}/{path}", headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        return self.opener.open(request, timeout=30)

    def get(self, path):
        with self.open(path) as response:
            return json.load(response)

    def main(self):
        revision = self.get("git/ref/heads/main")["object"]["sha"]
        if not SHA.fullmatch(revision):
            raise ValueError("Unexpected revision for main")
        return revision

    def artifact_for(self, revision):
        query = urlencode({"head_sha": revision, "branch": "main", "event": "push", "per_page": 1})
        runs = self.get(f"actions/workflows/deploy.yml/runs?{query}")["workflow_runs"]
        if not runs:
            return None
        run = runs[0]
        if (run["status"], run["conclusion"], run["event"], run["head_branch"], run["head_sha"],
            run["repository"]["full_name"].lower(), run["head_repository"]["full_name"].lower()) != (
            "completed", "success", "push", "main", revision, REPOSITORY, REPOSITORY,
        ):
            return None
        name = f"pervaya-liniya-{revision}-{int(run['run_attempt'])}"
        query = urlencode({"name": name, "per_page": 1})
        artifacts = self.get(f"actions/runs/{int(run['id'])}/artifacts?{query}")["artifacts"]
        if not artifacts or artifacts[0]["name"] != name or artifacts[0]["expired"]:
            return None
        artifact = artifacts[0]
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", artifact.get("digest") or ""):
            raise ValueError("The workflow artifact has no SHA-256 digest")
        return artifact

    def download(self, artifact, directory):
        zipped = directory / "artifact.zip"
        with self.open(f"actions/artifacts/{int(artifact['id'])}/zip") as response, zipped.open("wb") as target:
            shutil.copyfileobj(response, target)
        if "sha256:" + digest(zipped) != artifact["digest"]:
            raise ValueError("The downloaded artifact does not match GitHub's SHA-256 digest")
        archive = directory / ARCHIVE_NAME
        with ZipFile(zipped) as bundle:
            if bundle.namelist() != [ARCHIVE_NAME]:
                raise ValueError("The workflow artifact must contain only the image archive")
            with bundle.open(ARCHIVE_NAME) as source, archive.open("wb") as target:
                shutil.copyfileobj(source, target)
        return archive


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def docker(*args):
    result = subprocess.run(["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            encoding="utf-8", errors="replace", timeout=180)
    if result.returncode:
        raise RuntimeError(f"Docker {args[0]} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


class App:
    def __init__(self, project, files, port, directory):
        self.compose = ["compose", "--project-name", project]
        for file in files:
            self.compose.extend(("--file", str(file.resolve(strict=True))))
        self.health = f"http://127.0.0.1:{port}/health"
        self.rollback_tag = f"{IMAGE}:rollback-{project}"
        self.override = directory / "compose.image.json"

    def live_image(self):
        container = docker(*self.compose, "ps", "--status", "running", "--quiet", "app")
        if not container:
            raise RuntimeError("Start the Compose app before enabling updates so there is an image to restore")
        return docker("inspect", "--format", "{{.Image}}", container)

    def switch(self, image):
        expected = docker("image", "inspect", "--format", "{{.Id}}", image)
        temporary = self.override.with_suffix(".tmp")
        temporary.write_text(json.dumps({"services": {"app": {"image": image}}}), encoding="utf-8")
        temporary.replace(self.override)
        docker(*self.compose, "--file", str(self.override), "up", "--detach", "--no-deps", "--no-build",
               "--pull", "never", "--wait", "--wait-timeout", "45", "app")
        if self.live_image() != expected:
            raise RuntimeError("Compose started a different application image")
        with urlopen(self.health, timeout=5) as response:
            if json.load(response).get("status") != "ok":
                raise RuntimeError("The application returned an unhealthy response")

    def load(self, archive, revision):
        image = f"{IMAGE}:{revision}"
        docker("image", "load", "--input", str(archive))
        meta = json.loads(docker("image", "inspect", "--format", "{{json .}}", image))
        label = (meta["Config"].get("Labels") or {}).get(REVISION_LABEL)
        if label != revision or (meta["Os"], meta["Architecture"]) != ("linux", "amd64"):
            raise ValueError("The loaded image has the wrong revision or platform")
        return image, meta["Id"]


class Deployment:
    def __init__(self, app, directory):
        self.app = app
        self.file = directory / "state.json"
        self.state = json.loads(self.file.read_text(encoding="utf-8")) if self.file.exists() else {}

    def save(self, **fields):
        self.state.update(fields)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.state, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.file)

    def rollback(self):
        backup = self.state.get("previous")
        if not backup:
            raise RuntimeError("No previous image has been recorded")
        self.app.switch(backup)
        self.save(pending=False)
        print(f"Restored {backup}")

    def update(self, archive, revision, receipt):
        image, expected = self.app.load(archive, revision)
        previous = self.app.live_image()
        if previous == expected:
            self.save(attempted=receipt, pending=False)
            print(f"{revision} is already running")
            return
        docker("image", "tag", previous, self.app.rollback_tag)
        self.save(attempted=receipt, previous=self.app.rollback_tag, pending=True)
        try:
            self.app.switch(image)
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
            self.rollback()
            raise RuntimeError(f"Deployment failed for {revision}. Previous image restored. {error}") from None
        self.save(pending=False)
        print(f"Deployed {revision}")


@contextmanager
def exclusive(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "deploy.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            from msvcrt import LK_NBLCK, locking
            locking(lock.fileno(), LK_NBLCK, 1)
        else:
            from fcntl import LOCK_EX, LOCK_NB, flock
            flock(lock, LOCK_EX | LOCK_NB)
        yield


def main(args):
    directory = args.state_dir.resolve()
    app = App(args.project, args.compose_file, args.port, directory)
    with exclusive(directory):
        deploy = Deployment(app, directory)
        if args.rollback or deploy.state.get("pending"):
            deploy.rollback()
            return
        if args.archive:
            archive = args.archive.resolve(strict=True)
            receipt = f"local:{args.revision}:{digest(archive)}"
            if deploy.state.get("attempted") != receipt:
                deploy.update(archive, args.revision, receipt)
            return

        token = args.token_file.read_text(encoding="utf-8").strip()
        if not token:
            raise ValueError("The GitHub token file is empty")
        github = GitHub(token)
        revision = github.main()
        artifact = github.artifact_for(revision)
        if not artifact:
            print("No successful deploy workflow artifact for the current main revision")
            return
        receipt = f"github:{revision}:{artifact['id']}"
        if deploy.state.get("attempted") == receipt:
            return
        with TemporaryDirectory(dir=directory) as work:
            archive = github.download(artifact, Path(work))
            if github.main() != revision:
                print("main advanced while the artifact was downloading")
                return
            deploy.update(archive, revision, receipt)


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--compose-file", required=True, action="append", type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--state-dir", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--token-file", type=Path, help="read-only GitHub token for normal updates")
    mode.add_argument("--archive", type=Path, help="local image.tar.gz for rehearsal")
    mode.add_argument("--rollback", action="store_true", help="restore the previous successful image")
    parser.add_argument("--revision", help="image revision when using a local archive")
    args = parser.parse_args()
    if not PROJECT_NAME.fullmatch(args.project) or not 1 <= args.port <= 65535:
        parser.error("Provide a valid Compose project name and loopback port")
    if args.archive and (not args.revision or not SHA.fullmatch(args.revision)):
        parser.error("--archive requires a 40-character --revision")
    if args.revision and not args.archive:
        parser.error("--revision is only used with --archive")
    return args


if __name__ == "__main__":
    try:
        main(arguments())
    except (RuntimeError, OSError, ValueError, KeyError, BadZipFile, subprocess.SubprocessError) as error:
        print(f"Deploy: {error}", file=sys.stderr)
        sys.exit(1)

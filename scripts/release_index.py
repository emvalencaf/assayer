"""What the package index holds for a release, and how a build compares with it."""

import hashlib
import io
import json
import os
import urllib.error
import urllib.request
import zipfile

DISTRIBUTION = "llm-assayer-eval"


class IndexUnavailableError(Exception):
    """The package index did not answer, or did not deliver what it lists."""


def fetch(url):
    """The bytes at ``url``, or None when there is nothing there."""
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise IndexUnavailableError(
            f"cannot ask the package index: HTTP {error.code} for {url}"
        ) from None
    except OSError as error:
        raise IndexUnavailableError(f"cannot ask the package index: {error} for {url}") from None


def indexed_files(version):
    """The files the package index holds for the version, by name."""
    base = os.environ.get("PYPI_URL", "https://pypi.org")
    page = fetch(f"{base}/pypi/{DISTRIBUTION}/{version}/json")
    if page is None:
        return {}
    return {file["filename"]: file for file in json.loads(page)["urls"]}


def has_distribution(names):
    """Whether the file names hold both a wheel and an sdist."""
    return all(any(name.endswith(end) for name in names) for end in (".whl", ".tar.gz"))


def matches(data, file):
    """Whether ``data`` is the file the index lists."""
    return hashlib.sha256(data).hexdigest() == file["digests"]["sha256"]


def download(file):
    data = fetch(file["url"])
    if data is None or not matches(data, file):
        raise IndexUnavailableError(f"cannot download {file['filename']} from the package index")
    return data


def wheel_contents(data, package):
    """What the wheel installs and depends on, without what changes between two builds."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        installed = {
            name: archive.read(name)
            for name in archive.namelist()
            if name.startswith(f"{package}/")
        }
        (metadata,) = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        headers = archive.read(metadata).decode().split("\n\n")[0].splitlines()
    kept = ("Requires-Dist:", "Provides-Extra:", "Requires-Python:", "Version:")
    return installed, sorted(line for line in headers if line.startswith(kept))

#!/usr/bin/env python3
"""Acquire pinned Plex codec assets on the approved egress worker only."""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import urllib.request

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("manifest", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
if socket.gethostname().split(".")[0] != "k3s-worker-02":
    raise SystemExit("Run acquisition only on approved egress host k3s-worker-02")
manifest = json.loads(args.manifest.read_text())
output = args.output / manifest["cacheDirectory"]
output.mkdir(parents=True, exist_ok=True)
for item in manifest["files"]:
    if Path(item["file"]).name != item["file"]:
        raise SystemExit("Invalid asset filename")
    if not item["url"].startswith("https://downloads.plex.tv/codecs/"):
        raise SystemExit("Unexpected asset origin")
    with urllib.request.urlopen(item["url"], timeout=60) as response:
        if not response.url.startswith("https://downloads.plex.tv/codecs/"):
            raise SystemExit("Unexpected redirect origin")
        data = response.read()
    if hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise SystemExit("Checksum mismatch: " + item["file"])
    temporary = output / (item["file"] + ".part")
    temporary.write_bytes(data)
    temporary.replace(output / item["file"])
    print(item["file"], item["sha256"])
print("Verified codec directory:", output)

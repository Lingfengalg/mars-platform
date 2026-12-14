"""Preflight for selected staged changes. No network, writes, or automatic publication."""
from pathlib import PurePosixPath
import re
import subprocess
import sys

def git(*args):
    return subprocess.check_output(["git", *args])

def main():
    if git("rev-parse", "--show-prefix").strip():
        sys.exit("Run from the repository root.")
    remote = git("remote", "get-url", "--push", "--all", "origin").decode().splitlines()
    if len(remote) != 1 or remote[0].removesuffix(".git") not in {
        "https://github.com/Lingfengalg/mars-platform",
        "git@github.com:Lingfengalg/mars-platform",
        "ssh://git@github.com/Lingfengalg/mars-platform",
    }:
        sys.exit("Wrong or ambiguous push destination.")
    names = git("diff", "--cached", "--no-renames", "--name-only", "-z", "--diff-filter=ACMRT").split(b"\0")
    names = [x.decode("utf8") for x in names if x]
    if not names:
        sys.exit("No staged additions or changes. Review deletions separately.")
    blocked = []
    for path in names:
        p = PurePosixPath(path.lower())
        forbidden = {".venv",".ssh",".aws","private","uploads","node_modules","local_only","captures","__pycache__","weights","secrets"}
        if (p.name.startswith(".env") or forbidden.intersection(p.parts)
                or re.search(r"\.(?:db|sqlite3?)(?:-.*)?$|\.(?:pem|key|pfx|p12|pkl|pt|pth|safetensors|ckpt|onnx|heic|zip|tar|7z|rar|log)$",p.name)):
            blocked.append((path,"local-only path"))
            continue
        obj = ":" + path
        if int(git("cat-file","-s",obj)) > 30 * 1024 * 1024:
            blocked.append((path,"large file: provide manifest and hash instead"))
            continue
        data = git("show",obj)
        if b"\0" in data[:8192]:
            print("REVIEW BINARY MANUALLY:",path)
            continue
        if re.search(rb"(?:gh[pousr]_|github_pat_|sk-|hf_)[A-Za-z0-9_-]{20,}|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|://[^/\s:@]+:[^/\s@]+@",data):
            blocked.append((path,"possible secret"))
    for path, reason in blocked:
        print("BLOCKED:",path,reason)
    if blocked:
        sys.exit(1)
    print("Basic checks passed for",len(names),"paths. Inspect the staged diff, private data and binaries manually.")

if __name__ == "__main__":
    main()

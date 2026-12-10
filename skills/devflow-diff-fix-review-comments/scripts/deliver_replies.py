#!/usr/bin/env python3
"""Deliver an approved Arcanum reply manifest. See references/reply-delivery.md."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class DeliveryError(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(path, value):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


def arc_token():
    token = os.environ.get("ARC_OAUTH_TOKEN") or os.environ.get("ARC_TOKEN")
    if token:
        return token
    file = Path.home() / ".arc/token"
    if file.is_file():
        return file.read_text().strip()
    return subprocess.check_output(["arc", "token", "show"], text=True).strip()


class Arcanum:
    def __init__(self, pr, cli):
        if type(pr) is not int or pr <= 0:
            raise DeliveryError("Invalid PR id")
        self.pr = pr
        self.cli = str(cli)
        self.token = arc_token()

    def comments(self):
        fields = "id,user(login,name),content,issue_status,draft,reply_to_id"
        url = f"https://agentproxy.yandex.net/arcanum-api/api/v1/review-requests/{self.pr}/comments?fields={fields}"
        req = Request(url, headers={"Authorization": f"OAuth {self.token}"})
        for attempt in range(4):
            try:
                with urlopen(req, timeout=30) as response:
                    rows = json.load(response)["data"]
                break
            except HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                    raise
                time.sleep(2 ** attempt)
        return normalize(rows)

    def check_revision(self, manifest):
        status = json.loads(subprocess.check_output(
            ["arc", "pr", "status", "--json", str(self.pr)]))
        iteration = json.loads(subprocess.check_output(
            [self.cli, "--json", "diff-sets", str(self.pr), "--latest"]))
        if (status["id"] != self.pr or status["from_id"] != manifest["head"]
                or iteration["id"] != manifest["diff_set"]
                or iteration["status"] != manifest["diff_set_status"]):
            raise DeliveryError("PR head or iteration changed; reconcile delivery before replying")

    def post(self, target, body):
        with tempfile.NamedTemporaryFile() as out:
            out.write(body)
            out.flush()
            proc = subprocess.run(
                [self.cli, "--json", "reply", "--", str(target), "--draft", "false",
                 "--content-file", out.name], stdout=subprocess.PIPE)
        if proc.returncode == 0:
            return json.loads(proc.stdout)["id"]
        return None  # Even an HTTP error can follow a successful write.


def normalize(rows):
    if not isinstance(rows, list):
        raise DeliveryError("Expected an array of PR comments")
    return [{"id": r["id"], "parent": r.get("reply_to_id"), "text": r["content"],
             "author": r["user"].get("login") or r["user"]["name"],
             "draft": r.get("draft", False), "status": r.get("issue_status")}
            for r in rows]


def thread(rows, target):
    by_id = {r["id"]: r for r in rows}
    if target not in by_id:
        raise DeliveryError(f"Target {target} missing from PR")
    children = {}
    for row in rows:
        children.setdefault(row["parent"], []).append(row["id"])
    result = {}
    todo = [target]
    while todo:
        node = todo.pop()
        if node in result:
            raise DeliveryError(f"Cycle in discussion {target}")
        result[node] = by_id[node]
        todo.extend(children.get(node, ()))
    return result


def matches(rows, target, author, text):
    return [r["id"] for r in rows if r["parent"] == target and r["author"] == author
            and r["draft"] is False and r["text"] == text]


def deliver(path, manifest, api):
    baseline = json.loads((path.parent / manifest["snapshot"]).read_bytes())
    if baseline["pr"] != manifest["pr"] or not manifest["author"]:
        raise DeliveryError("Snapshot PR or reply author is invalid")
    bodies = {}
    for item in manifest["replies"]:
        target = item["target"]
        if type(target) is not int or not target or target in bodies:
            raise DeliveryError(f"Invalid or duplicate target: {target}")
        thread(baseline["comments"], target)
        body = (path.parent / item["file"]).read_bytes()
        if not re.match(r"^(Да|Частично|Нет)\b", body.decode()):
            raise DeliveryError(f"Invalid reply prefix for {target}")
        bodies[target] = body
    if not bodies:
        raise DeliveryError("Empty reply manifest")
    signature = digest(json.dumps([manifest, baseline, [digest(b) for b in bodies.values()]],
                                  sort_keys=True).encode())
    journal = path.with_suffix(".delivery.json")
    with journal.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.loads(journal.read_text()) if journal.exists() else {
            "package": signature, "pr": manifest["pr"], "attempts": {}}
        if state["package"] != signature:
            raise DeliveryError("Package changed; reconcile the existing journal")
        attempts = state["attempts"]
        api.check_revision(manifest)
        current = api.comments()
        for target, body in bodies.items():
            key = str(target)
            text = body.decode()
            if key not in attempts:
                confirmed = {r["reply_id"] for r in attempts.values() if r.get("confirmed")}
                for pending in bodies:
                    if str(pending) in attempts:
                        continue
                    live = thread(current, pending)
                    if {i: r for i, r in live.items() if i not in confirmed} != thread(
                            baseline["comments"], pending):
                        raise DeliveryError(f"Discussion {pending} changed; reconcile before sending")
                existing = matches(current, target, manifest["author"], text)
                if existing:
                    raise DeliveryError(f"Identical public reply already exists at {target}: {existing}")
                attempts[key] = {"before": [r["id"] for r in current if r["parent"] == target],
                                 "sha256": digest(body)}
                save(journal, state)
                reply_id = api.post(target, body)
                if reply_id is not None:
                    attempts[key]["reply_id"] = reply_id
                    save(journal, state)
                current = api.comments()

            attempt = attempts[key]
            ids = [i for i in matches(current, target, manifest["author"], text)
                   if i not in attempt["before"]]
            if len(ids) != 1 or attempt.get("reply_id", ids[0]) != ids[0]:
                raise DeliveryError(f"Public reply to {target} unconfirmed; resume with the same manifest")
            attempt.update(reply_id=ids[0], confirmed=True)
            save(journal, state)
            print(f"{target} -> {ids[0]}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=Path.home() / ".agents/skills/arcanum/scripts/arcanum-cli.sh")
    commands = parser.add_subparsers(dest="command", required=True)
    snap = commands.add_parser("snapshot", help="Print a read-only discussion snapshot")
    snap.add_argument("pr", type=int)
    send = commands.add_parser("send", help="Deliver or resume the same approved manifest")
    send.add_argument("manifest", type=Path)
    args = parser.parse_args()
    if args.command == "snapshot":
        print(json.dumps({"pr": args.pr, "comments": Arcanum(args.pr, args.cli).comments()}, ensure_ascii=False))
    else:
        manifest = json.loads(args.manifest.read_bytes())
        deliver(args.manifest, manifest, Arcanum(manifest["pr"], args.cli))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, DeliveryError, subprocess.SubprocessError) as exc:
        sys.exit(f"Delivery stopped: {exc}")

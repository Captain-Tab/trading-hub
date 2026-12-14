"""研究入口。只将同一进程内核验过的快照正文交给调用方。"""
import argparse
from datetime import datetime
import json
import re
import sys

from contract import Snapshot, digest
from check import Cache, LIMIT, consume_checked, inspect_bytes, inspect_local, track_version


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("重复字段")
    return result


def deliver(snapshot, post_id=None, review=None, *, search=None):
    result = read_verified(snapshot, post_id, review, search=search)
    return {**result, "phase": "partial" if result["text"] is None else "complete"}


def read_verified(snapshot, post_id=None, review=None, *, search=None):
    if not isinstance(snapshot, Snapshot):
        return {"text": None, "error": "unverified-input"}
    item = snapshot.record()
    text = consume_checked(snapshot, item, review)
    response = {"record": item, "text": None}
    if text is None:
        return response
    if search is not None or post_id is not None or text.lstrip().startswith("{"):
        try:
            payload = json.loads(text, object_pairs_hook=unique_object)
        except (ValueError, RecursionError):
            if post_id is not None or snapshot.name.lower().endswith(".json"):
                response["error"] = "unverified-json"
                return response
            payload = None
        envelope = isinstance(payload, dict) and (
            payload.get("source") == "x-api" or ("postId" in payload and "post" in payload))
        if search is None and post_id is None and not envelope:
            response["text"] = text
            return response
        try:
            post = payload["post"]
            if search is not None:
                author, start, stop = search
                timestamp = post["created_at"]
                if (post_id is not None or not re.fullmatch(r"[0-9]{1,20}", author)
                        or post["author_id"] != author or not timestamp.endswith("Z")):
                    raise ValueError
                published = datetime.fromisoformat(timestamp[:-1]+"+00:00").timestamp()*1000
                if not int(start) <= published < int(stop):
                    raise ValueError
                # 搜索身份依据是预先绑定的作者和窗口，帖子标识仅用于校验内部一致性。
                post_id = post["id"]
            if (not isinstance(post_id, str) or not re.fullmatch("[0-9]+", post_id) or payload["source"] != "x-api"
                    or payload["postId"] != post_id or post["id"] != post_id
                    or payload["url"] != f"https://x.com/i/status/{post_id}"):
                raise ValueError
            original = ((post.get("article") or {}).get("plain_text")
                        or (post.get("note_tweet") or {}).get("text") or post.get("text"))
            if not isinstance(original, str) or not original.strip() or payload["text"] != original:
                raise ValueError
            # 文本入口也能收到采集响应，交付前确认正文可编码。
            original.encode("utf-8")
            text = original
        except (ValueError, KeyError, AttributeError, TypeError):
            response["error"] = "unverified-post"
            return response
    response["text"] = text
    return response


def select_sources(candidates, existing=(), *, collect=False):
    """候选包含已核实原文标识、阅读范围与本次受限快照。"""
    readings, additions = [], []
    known = set(existing)
    versions = {}
    pending = []
    for identity, scope, snapshot in candidates:
        # 预期 ID 只能来自调用方核实的原链接，不能信任响应自报的 ID。
        link = re.fullmatch(r"https://x[.]com/i/status/([0-9]+)", identity or "")
        result = deliver(snapshot, link[1] if link else None)
        text = result["text"]
        keys = []
        if "record" in result:
            record = result["record"]
            key = (record["sourceId"], record["item"])
            track_version(versions, key, record["sha256"])
            keys.append(key)
        if link and text:
            track_version(versions, identity, digest(text.encode()))
            keys.append(identity)
        pending.append((identity, scope, text, keys))

    for identity, scope, text, keys in pending:
        if not text or scope not in ("正文", "摘要") or any(versions[k] is None for k in keys):
            readings.append((identity, "仅取得链接", None))
            continue
        readings.append((identity, scope, text))
        if collect and identity and identity not in known:
            additions.append(identity)
            known.add(identity)
    return readings, additions


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root")
    parser.add_argument("--path")
    parser.add_argument("--stdin", action="store_true")
    parser.add_argument("--source-id")
    parser.add_argument("--item")
    parser.add_argument("--post-id")
    parser.add_argument("--search", nargs=3, metavar=("AUTHOR","FROM_MS","TO_MS"))
    args = parser.parse_args()
    try:
        cache = Cache()
        if args.stdin and args.source_id and args.item and not (args.root or args.path):
            snap = inspect_bytes(args.source_id, args.item, sys.stdin.buffer.read(LIMIT+1), cache)
        elif args.root and args.path and not (args.stdin or args.source_id or args.item):
            snap = inspect_local(args.root, args.path, cache)
        else:
            raise ValueError
        record = snap.record()
        cache.associate(record["sourceId"], record["item"], [record])
        result = deliver(snap, args.post_id, search=args.search)
        if cache.failed:
            result["warning"] = "cache-unavailable"
    except (ValueError, OSError):
        result = {"text": None, "error": "unverified-input", "phase":"partial"}
    print(json.dumps(result, ensure_ascii=False))
    return int(result["text"] is None)


if __name__ == "__main__":
    sys.exit(main())

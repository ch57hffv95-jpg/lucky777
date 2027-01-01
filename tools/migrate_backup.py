#!/usr/bin/env python3
"""LUCKY777 備份遷移（本機版，唔上載任何嘢）。

讀 Tsui 備份 JSON，將 cards[].image / pools[].entries[].cardImage 入面嘅
base64 data URL 抽出做圖片檔，state 入面改存 Supabase Storage 路徑
(cards/<cardId>.jpg)，輸出 migrated-state.json + images/ + migration-report.json。

之後上載步驟（Supabase 開好先做，唔喺呢個 script 入面）：
  1. 將 images/ 入面嘅檔案上載去 private bucket `card-images`，
     路徑保持 cards/<檔名>（同 state 入面嘅路徑一致）。
  2. 將 migrated-state.json 內容 insert 入 app_state (id=1, version=1)。

用法：
  python3 tools/migrate_backup.py \
    --input ~/workspace/user/files/<備份>.json \
    --out-dir ~/workspace/lucky777/migrated
"""
import argparse
import base64
import copy
import hashlib
import json
import pathlib
import re
import sys

EXPECTED = {"venues": 6, "cards": 143, "trades": 46, "pools": 13, "ledger": 159}
DATA_URL_RE = re.compile(r"^data:(image/[\w.+-]+);base64,(.*)$", re.S)
EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


def safe_id(value, fallback):
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", str(value or ""))
    return cleaned or fallback


def totals(state):
    """現金流相關總數：改寫前後必須一致（圖片欄位除外）。"""
    ledger = state.get("ledger", [])
    cards = state.get("cards", [])
    trades = state.get("trades", [])
    pools = state.get("pools", [])
    return {
        "ledger_income": sum(float(x.get("amount") or 0) for x in ledger if x.get("flowType") == "income"),
        "ledger_expense": sum(float(x.get("amount") or 0) for x in ledger if x.get("flowType") == "expense"),
        "ledger_other": sum(float(x.get("amount") or 0) for x in ledger if x.get("flowType") not in ("income", "expense")),
        "cards_cost": sum(float(c.get("cost") or 0) for c in cards),
        "cards_market": sum(float(c.get("marketPrice") or 0) for c in cards),
        "cards_in_stock": sum(1 for c in cards if c.get("status") == "在庫中"),
        "trades_profit": sum(float(t.get("profit") or 0) for t in trades),
        "pools_completed": sum(1 for p in pools if p.get("status") == "completed"),
        "pools_active": sum(1 for p in pools if p.get("status") != "completed"),
        "pool_entries": sum(len(p.get("entries") or []) for p in pools),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()

    src = pathlib.Path(args.input).expanduser()
    out = pathlib.Path(args.out_dir).expanduser()
    images_dir = out / "images" / "cards"
    images_dir.mkdir(parents=True, exist_ok=True)

    raw = src.read_bytes()
    state = json.loads(raw.decode("utf-8"))
    before_totals = totals(state)
    counts = {k: len(state.get(k) or []) for k in EXPECTED}
    errors = []
    for key, expected in EXPECTED.items():
        if counts[key] != expected:
            errors.append(f"{key} count {counts[key]} != expected {expected}")
    for key in ("venues", "cards", "trades", "pools", "ledger"):
        ids = [x.get("id") for x in state.get(key) or []]
        if len(ids) != len(set(ids)):
            errors.append(f"{key} has duplicate ids")

    migrated = copy.deepcopy(state)
    by_hash = {}          # sha256 -> storage path (dedupe identical images)
    extracted = []        # {path, bytes, sha256}
    refs_rewritten = 0
    refs_kept = []

    def rewrite(value, hint_id):
        nonlocal refs_rewritten
        if not isinstance(value, str) or not value:
            return value
        m = DATA_URL_RE.match(value)
        if not m:
            refs_kept.append({"hint": str(hint_id), "kind": value[:30]})
            return value
        mime, b64 = m.group(1), m.group(2)
        blob = base64.b64decode(b64)
        digest = hashlib.sha256(blob).hexdigest()
        if digest in by_hash:
            refs_rewritten += 1
            return by_hash[digest]
        ext = EXT.get(mime, "jpg")
        name = f"{safe_id(hint_id, 'card')}.{ext}"
        path = f"cards/{name}"
        target = images_dir / name
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            name = f"{safe_id(hint_id, 'card')}-{digest[:8]}.{ext}"
            path = f"cards/{name}"
            target = images_dir / name
        target.write_bytes(blob)
        by_hash[digest] = path
        extracted.append({"path": path, "bytes": len(blob), "sha256": digest})
        refs_rewritten += 1
        return path

    for card in migrated.get("cards") or []:
        if card.get("image"):
            card["image"] = rewrite(card["image"], card.get("id"))
    for pool in migrated.get("pools") or []:
        for entry in pool.get("entries") or []:
            if entry.get("cardImage"):
                entry["cardImage"] = rewrite(entry["cardImage"], entry.get("cardId") or pool.get("id"))

    after_totals = totals(migrated)
    if before_totals != after_totals:
        errors.append(f"totals changed: before={before_totals} after={after_totals}")
    leftover = json.dumps(migrated).count("data:image")
    if leftover:
        errors.append(f"{leftover} data:image references remain in migrated state")

    state_path = out / "migrated-state.json"
    state_path.write_text(json.dumps(migrated, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {
        "input": str(src),
        "input_bytes": len(raw),
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "counts": counts,
        "expected_counts": EXPECTED,
        "totals_before": before_totals,
        "totals_after": after_totals,
        "images_extracted_unique": len(extracted),
        "image_refs_rewritten": refs_rewritten,
        "image_refs_kept_non_data_url": refs_kept,
        "images_total_bytes": sum(x["bytes"] for x in extracted),
        "migrated_state": str(state_path),
        "migrated_state_bytes": state_path.stat().st_size,
        "errors": errors,
    }
    (out / "migration-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in
                      ("counts", "images_extracted_unique", "image_refs_rewritten",
                       "images_total_bytes", "migrated_state_bytes", "errors")},
                     ensure_ascii=False, indent=2))
    if errors:
        print("VALIDATION FAILED", file=sys.stderr)
        return 1
    print("OK: migrated state + images written to", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

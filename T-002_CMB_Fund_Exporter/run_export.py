#!/usr/bin/env python3
"""Orchestrator and offline verification suite for T-002_CMB_Fund_Exporter."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
COLLECTOR_PS1 = ROOT / "adb_ocr_collector.ps1"
FEISHU_SYNC_PY = ROOT / "feishu_sheet_sync.py"
CACHE_DIR = ROOT / ".cache"


def normalize_ocr_text(text: str) -> str:
    """Reference Python mirror of adb_ocr_collector.ps1's Normalize-OcrText rules."""
    t = text.strip()
    t = re.sub(r"(?<=\d)[,，](?=\d{3}(?:\D|$))", "", t)
    t = re.sub(r"(202\d)[一·•．。,/\-—–](\d{2})[一·•．。,/\-—–](\d{2})", r"\1-\2-\3", t)
    t = re.sub(r"(?<=\d)[·•．。,](?=\d)", ".", t)
    t = re.sub(r"[一\-—–]{2,}", "--", t)
    return t


def normalize_product_name(text: str) -> str:
    s = text.strip()
    s = (
        s.replace("Å*", "联")
        .replace("IOO", "100")
        .replace("（QD围人民币", "(QDII)人民币")
        .replace("（QD人民币", "(QDII)人民币")
        .replace("（QDII人民币", "(QDII)人民币")
        .replace("QD丨I", "QDII")
        .replace("QD丨l", "QDII")
        .replace("QD围", "QDII")
        .replace("QDA", "QDII A")
        .replace("QD日C", "QDII C")
        .replace("QD日A", "QDII A")
        .replace("(QDII)c", "(QDII)C")
        .replace("（QDII）c", "（QDII）C")
        .replace("人民币c", "人民币C")
        .replace("厶匕口", "混合")
    )
    return s.rstrip(">〉》").strip()


def validate_record(rec: dict, expect_amt: str | None = None) -> tuple[bool, str]:
    errs: list[str] = []
    if not re.fullmatch(r"202\d-\d{2}-\d{2}", str(rec.get("确认日期", ""))):
        errs.append("bad_confirm_date")
    if not rec.get("交易产品"):
        errs.append("empty_product")
    wtype = str(rec.get("委托类型", ""))
    if not wtype:
        errs.append("empty_wtype")
    is_div = bool(re.search(r"红利|分红", wtype))
    contract = str(rec.get("合同号", ""))
    if not is_div and not re.fullmatch(r"\d{22}", contract):
        errs.append("bad_contract")

    if expect_amt and rec.get("交易状态") == "成功":
        m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)(元|份)", expect_amt)
        if m:
            num, unit = float(m.group(1)), m.group(2)
            sh = float(rec["确认份额"])
            if unit == "元" and not is_div:
                nav = float(rec["净值"])
                fee = float(rec["确认费用"])
                diff = min(abs(nav * sh + fee - num), abs(nav * sh - fee - num))
                if diff > max(0.08, num * 0.001):
                    errs.append(f"math_diff={diff:.4f}")
            elif unit == "份":
                if abs(sh - num) > 0.05:
                    errs.append(f"share_diff={abs(sh - num):.4f}")
    elif rec.get("交易状态") in ("失败", "已撤单"):
        if float(rec["确认份额"]) != 0.0:
            errs.append("nonzero_failed_shares")
    return len(errs) == 0, "; ".join(errs)


def overlap_stitch(prev_sigs: list[str], curr_sigs: list[str]) -> int:
    """Return longest suffix-prefix overlap count between adjacent viewports."""
    for k in range(min(len(prev_sigs), len(curr_sigs)), 0, -1):
        if prev_sigs[-k:] == curr_sigs[:k]:
            return k
    return 0


def run_ps1(args: list[str]) -> subprocess.CompletedProcess:
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(COLLECTOR_PS1), *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)


def run_self_test() -> int:
    # 1. Python OCR normalizer ordering assertions
    assert normalize_ocr_text("2026一12一08") == "2026-12-08"
    assert normalize_ocr_text("2026·12·07") == "2026-12-07"
    assert normalize_ocr_text("1·1573") == "1.1573"
    assert normalize_ocr_text("1,234·56元") == "1234.56元"
    assert normalize_ocr_text("一一") == "--"
    assert normalize_product_name("测试港股通低波红利ETFÅ*接A") == "测试港股通低波红利ETF联接A"
    assert normalize_product_name("测试标普IOO等权重指数（QD围人民币") == "测试标普100等权重指数(QDII)人民币"
    assert normalize_product_name("测试纳斯达克100指数发起式(QDII)c>") == "测试纳斯达克100指数发起式(QDII)C"

    # 2. Overlap stitching assertions (including duplicate adjacent items)
    assert overlap_stitch(["A", "B", "B2"], ["B", "B2", "C"]) == 2
    assert overlap_stitch(["A", "B"], ["B", "B", "C"]) == 1
    assert overlap_stitch(["A", "B"], ["C", "D"]) == 0

    # 3. Record invariant assertions (定投成功 / 定投失败 / 红利 / 赎回)
    ok1, e1 = validate_record(
        {
            "交易状态": "成功",
            "净值": "1.1573",
            "确认份额": "43.16",
            "确认费用": "0.05",
            "确认日期": "2026-12-08",
            "交易产品": "测试港股通低波红利ETF联接A",
            "委托类型": "定时定额投资",
            "合同号": "9900000000000000000001",
        },
        expect_amt="50.00元",
    )
    assert ok1, e1
    ok2, e2 = validate_record(
        {
            "交易状态": "失败",
            "净值": "1.5758",
            "确认份额": "0.00",
            "确认费用": "0.00",
            "确认日期": "2026-12-08",
            "交易产品": "测试纳斯达克100指数(QDII)人民币C",
            "委托类型": "定时定额投资",
            "合同号": "9900000000000000000002",
        },
        expect_amt="10.00元",
    )
    assert ok2, e2
    ok3, e3 = validate_record(
        {
            "交易状态": "成功",
            "净值": "1.1333",
            "确认份额": "163.09",
            "确认费用": "0.00",
            "确认日期": "2026-12-08",
            "交易产品": "测试中证红利ETF联接A",
            "委托类型": "红利",
            "合同号": "",
        },
        expect_amt="163.09份",
    )
    assert ok3, e3

    # 4. Feishu matrix builder assertion
    sys.path.insert(0, str(ROOT))
    import feishu_sheet_sync  # noqa: E402

    rows = feishu_sheet_sync.build_sheet_values(
        [
            {
                "交易状态": "成功",
                "币种": "人民币",
                "净值": "1.2345",
                "确认份额": "80.92",
                "确认费用": "0.12",
                "确认日期": "2026-12-07",
                "交易产品": "测试A",
                "委托类型": "定时定额投资",
                "交易日期": "2026-12-04",
                "合同号": "9900000000000000000001",
            }
        ]
    )
    assert len(rows) == 2 and rows[0][0] == "交易状态" and isinstance(rows[1][2], float) and isinstance(rows[1][9], str)

    # 4b. Local CSV exporter assertion (UTF-8 BOM, deduplicated, 22-digit contract preserved)
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        j_path = td_path / "sample.jsonl"
        c_path = td_path / "sample.csv"
        sample_rec = {
            "交易状态": "成功",
            "币种": "人民币",
            "净值": "1.2345",
            "确认份额": "80.92",
            "确认费用": "0.12",
            "确认日期": "2026-12-07",
            "交易产品": "测试A",
            "委托类型": "定时定额投资",
            "交易日期": "2026-12-04",
            "合同号": "9900000000000000000001",
        }
        j_path.write_text(json.dumps(sample_rec, ensure_ascii=False) + "\n", encoding="utf-8")
        cnt = export_jsonl_to_csv([j_path], c_path)
        assert cnt == 1
        csv_lines = c_path.read_text(encoding="utf-8-sig").splitlines()
        assert len(csv_lines) == 2 and "9900000000000000000001" in csv_lines[1]

    # 5. Live PowerShell WinRT In-Memory OCR Self-Test
    ps = run_ps1(["-SelfTestOcr"])
    if ps.returncode != 0:
        sys.stderr.write(ps.stdout + "\n" + ps.stderr + "\n")
        return ps.returncode

    ocr_stat = json.loads(ps.stdout.strip().splitlines()[-1])
    assert ocr_stat.get("ok") is True, ocr_stat
    print(json.dumps({"self_test": "PASS", "python_checks": 11, "winrt_ocr": ocr_stat}, ensure_ascii=False))
    return 0


def export_jsonl_to_csv(jsonl_paths: list[Path], out_csv: Path) -> int:
    """Export deduplicated JSONL records to a UTF-8-BOM CSV file."""
    sys.path.insert(0, str(ROOT))
    import feishu_sheet_sync  # noqa: E402

    records = feishu_sheet_sync.load_jsonl(jsonl_paths)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(feishu_sheet_sync.HEADERS)
        for rec in records:
            writer.writerow([str(rec.get(h, "") or "") for h in feishu_sheet_sync.HEADERS])
    return len(records)


def summarize_jsonl(path: Path) -> dict:
    recs = []
    seen_contracts: set[str] = set()
    dup_contracts = []
    anomalies = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        recs.append(r)
        c = str(r.get("合同号", "") or "")
        if c:
            if c in seen_contracts:
                dup_contracts.append(c)
            seen_contracts.add(c)
        if not r.get("verified", True):
            anomalies.append(r)
    by_date = Counter(str(r.get("确认日期", "")) for r in recs)
    by_status = Counter(str(r.get("交易状态", "")) for r in recs)
    by_type = Counter(str(r.get("委托类型", "")) for r in recs)
    return {
        "file": str(path),
        "total": len(recs),
        "anomalies": len(anomalies),
        "dup_contracts": dup_contracts,
        "by_date": dict(sorted(by_date.items(), reverse=True)),
        "by_status": dict(by_status),
        "by_type": dict(by_type),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="Run offline Python + WinRT OCR self-test")
    parser.add_argument("--preflight", action="store_true", help="Check ADB device unlock & CMB page state")
    parser.add_argument("--summarize", help="Summarize an existing JSONL cache file")
    parser.add_argument("--start-date", help="Inclusive confirm start date (yyyy-MM-dd)")
    parser.add_argument("--end-date", help="Inclusive confirm end date (yyyy-MM-dd)")
    parser.add_argument("--out-jsonl", help="JSONL cache path for collected records")
    parser.add_argument("--out-csv", help="Optional local CSV output path (UTF-8 with BOM)")
    parser.add_argument("--export-csv-only", action="store_true", help="Convert existing --out-jsonl / --extra-jsonl to --out-csv without running ADB")
    parser.add_argument("--max-records", type=int, default=0)
    parser.add_argument("--max-seek-pages", type=int, default=0)
    parser.add_argument("--max-scan-pages", type=int, default=0)
    parser.add_argument("--pull-to-refresh", action="store_true")
    parser.add_argument("--spreadsheet-token", help="Optional Feishu spreadsheet token to sync")
    parser.add_argument("--tab-title", help="Worksheet tab title for extracted range")
    parser.add_argument("--master-tab-title", help="Optional combined summary worksheet tab title")
    parser.add_argument("--extra-jsonl", action="append", default=[], help="Additional JSONL files merged into master tab")
    parser.add_argument("--rename-spreadsheet", help="Optional new spreadsheet title")
    parser.add_argument("--deliver-email", help="Optional Feishu/Lark user email for DM delivery")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    if args.self_test:
        return run_self_test()
    if args.preflight:
        ps = run_ps1(["-PreflightOnly"])
        print(ps.stdout.strip())
        if ps.stderr.strip():
            sys.stderr.write(ps.stderr)
        return ps.returncode
    if args.summarize:
        print(json.dumps(summarize_jsonl(Path(args.summarize)), ensure_ascii=False, indent=2))
        return 0
    if args.export_csv_only:
        if not args.out_csv:
            parser.error("--out-csv is required with --export-csv-only")
        src_paths = [Path(p) for p in args.extra_jsonl]
        if args.out_jsonl:
            src_paths.append(Path(args.out_jsonl))
        if not src_paths:
            parser.error("--out-jsonl or --extra-jsonl is required with --export-csv-only")
        written = export_jsonl_to_csv(src_paths, Path(args.out_csv))
        print(json.dumps({"csv": args.out_csv, "rows": written}, ensure_ascii=False))
        return 0

    if not args.start_date or not args.end_date:
        parser.error("--start-date and --end-date are required unless using --self-test / --preflight / --summarize")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out_jsonl = Path(args.out_jsonl) if args.out_jsonl else (CACHE_DIR / f"records_{args.start_date}_{args.end_date}.jsonl")

    ps_args = [
        "-StartDate",
        args.start_date,
        "-EndDate",
        args.end_date,
        "-OutJsonl",
        str(out_jsonl),
    ]
    if args.max_records > 0:
        ps_args.extend(["-MaxRecords", str(args.max_records)])
    if args.max_seek_pages > 0:
        ps_args.extend(["-MaxSeekPages", str(args.max_seek_pages)])
    if args.max_scan_pages > 0:
        ps_args.extend(["-MaxScanPages", str(args.max_scan_pages)])
    if args.pull_to_refresh:
        ps_args.append("-PullToRefresh")

    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(COLLECTOR_PS1), *ps_args],
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        return proc.returncode

    summary = summarize_jsonl(out_jsonl)
    if args.out_csv:
        all_paths = [Path(p) for p in args.extra_jsonl] + [out_jsonl]
        summary["csv"] = args.out_csv
        summary["csv_rows"] = export_jsonl_to_csv(all_paths, Path(args.out_csv))
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if args.spreadsheet_token:
        sync_cmd = [sys.executable, str(FEISHU_SYNC_PY), "--spreadsheet-token", args.spreadsheet_token]
        if args.rename_spreadsheet:
            sync_cmd.extend(["--rename-spreadsheet", args.rename_spreadsheet])
        if args.master_tab_title:
            all_paths = [*args.extra_jsonl, str(out_jsonl)]
            sync_cmd.extend(["--sheet-spec", f"{args.master_tab_title}:0={','.join(all_paths)}"])
        if args.tab_title:
            sync_cmd.extend(["--sheet-spec", f"{args.tab_title}={out_jsonl}"])
        if args.deliver_email:
            sync_cmd.extend(["--deliver-email", args.deliver_email])
        sync_proc = subprocess.run(sync_cmd, text=True, encoding="utf-8", check=False)
        return sync_proc.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

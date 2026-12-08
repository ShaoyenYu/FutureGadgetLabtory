#!/usr/bin/env python3
"""Sync verified CMB fund transaction JSONL records to a Feishu Spreadsheet and notify via DM."""

from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

HEADERS = [
    "交易状态",
    "币种",
    "净值",
    "确认份额",
    "确认费用",
    "确认日期",
    "交易产品",
    "委托类型",
    "交易日期",
    "合同号",
]

COL_WIDTHS = [90, 90, 100, 110, 100, 120, 320, 130, 120, 240]

DEFAULT_LARK_CLI = Path(os.environ.get("APPDATA", "")) / "npm" / "lark-cli.cmd"
_env_lark_api = os.environ.get("LARK_API_HELPER", "").strip()
DEFAULT_LARK_API = (
    Path(_env_lark_api)
    if _env_lark_api
    else Path.home() / "Documents" / "AI-Borne" / "workspaces" / "databp" / "skills" / "sk-lark-api-guide" / "lark_api.py"
)


def find_lark_cli() -> str:
    found = shutil.which("lark-cli.cmd") or shutil.which("lark-cli")
    if found:
        return found
    if DEFAULT_LARK_CLI.is_file():
        return str(DEFAULT_LARK_CLI)
    raise FileNotFoundError("lark-cli.cmd not found in PATH or %APPDATA%\\npm")


def lark_api_call(
    method: str,
    path: str,
    work_dir: Path,
    body: dict | None = None,
    params: dict | None = None,
    as_identity: str = "user",
) -> dict:
    """Invoke `lark-cli api` using relative @tmp files inside resolved work_dir."""
    resolved_dir = work_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    lark_cli = find_lark_cli()
    cmd = [lark_cli, "api", method.upper(), path, "--as", as_identity]
    temp_files: list[Path] = []
    uid = uuid.uuid4().hex[:8]
    try:
        if params is not None:
            p_name = f"_tmp_params_{uid}.json"
            p_path = resolved_dir / p_name
            p_path.write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")
            temp_files.append(p_path)
            cmd.extend(["--params", f"@{p_name}"])
        if body is not None:
            b_name = f"_tmp_body_{uid}.json"
            b_path = resolved_dir / b_name
            b_path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            temp_files.append(b_path)
            cmd.extend(["--data", f"@{b_name}"])

        proc = subprocess.run(
            cmd,
            cwd=str(resolved_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        if not stdout:
            raise RuntimeError(f"Empty output from lark-cli ({method} {path}): {stderr}")
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Non-JSON output from lark-cli ({method} {path}): {stdout}\n{stderr}") from exc
        if data.get("code") not in (0, None):
            raise RuntimeError(f"Feishu API error on {method} {path}: {json.dumps(data, ensure_ascii=False)}")
        return data
    finally:
        for tf in temp_files:
            tf.unlink(missing_ok=True)


def load_jsonl(paths: list[Path]) -> list[dict]:
    records: list[dict] = []
    seen_keys: set[str] = set()
    for path in paths:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            rec = json.loads(line)
            contract = str(rec.get("合同号", "") or "").strip()
            key = (
                contract
                if contract
                else f"DIV|{rec.get('确认日期', '')}|{rec.get('交易产品', '')}|{rec.get('确认份额', '')}|{rec.get('净值', '')}"
            )
            if key in seen_keys:
                continue
            seen_keys.add(key)
            records.append(rec)
    return records


def _to_number_or_str(val: object) -> float | str:
    s = str(val if val is not None else "").strip()
    if not s or s == "--":
        return s
    try:
        return float(s)
    except ValueError:
        return s


def build_sheet_values(records: list[dict]) -> list[list[object]]:
    rows: list[list[object]] = [list(HEADERS)]
    for rec in records:
        rows.append(
            [
                str(rec.get("交易状态", "")),
                str(rec.get("币种", "")),
                _to_number_or_str(rec.get("净值", "")),
                _to_number_or_str(rec.get("确认份额", "")),
                _to_number_or_str(rec.get("确认费用", "")),
                str(rec.get("确认日期", "")),
                str(rec.get("交易产品", "")),
                str(rec.get("委托类型", "")),
                str(rec.get("交易日期", "")),
                str(rec.get("合同号", "") or ""),
            ]
        )
    return rows


def ensure_tab(
    token: str,
    tab_title: str,
    desired_index: int | None,
    work_dir: Path,
) -> dict:
    meta = lark_api_call("GET", f"/open-apis/sheets/v3/spreadsheets/{token}/sheets/query", work_dir)
    sheets = meta.get("data", {}).get("sheets", [])
    for sh in sheets:
        if sh.get("title") == tab_title:
            return sh

    props: dict[str, object] = {"title": tab_title}
    if desired_index is not None:
        props["index"] = max(0, min(desired_index, len(sheets)))
    lark_api_call(
        "POST",
        f"/open-apis/sheets/v2/spreadsheets/{token}/sheets_batch_update",
        work_dir,
        body={"requests": [{"addSheet": {"properties": props}}]},
    )
    meta2 = lark_api_call("GET", f"/open-apis/sheets/v3/spreadsheets/{token}/sheets/query", work_dir)
    for sh in meta2.get("data", {}).get("sheets", []):
        if sh.get("title") == tab_title:
            return sh
    raise RuntimeError(f"Failed to locate created sheet tab {tab_title!r}")


def sync_single_tab(
    token: str,
    tab_title: str,
    records: list[dict],
    desired_index: int | None,
    work_dir: Path,
) -> dict:
    sheet_info = ensure_tab(token, tab_title, desired_index, work_dir)
    sid = sheet_info["sheet_id"]
    cur_rows = int(sheet_info.get("grid_properties", {}).get("row_count", 200))
    frozen_rows = int(sheet_info.get("grid_properties", {}).get("frozen_row_count", 0))

    matrix = build_sheet_values(records)
    last_row = len(matrix)

    if last_row > cur_rows:
        add_len = (last_row + 20) - cur_rows
        lark_api_call(
            "POST",
            f"/open-apis/sheets/v2/spreadsheets/{token}/dimension_range",
            work_dir,
            body={
                "dimension": {
                    "sheetId": sid,
                    "majorDimension": "ROWS",
                    "length": add_len,
                }
            },
        )

    if frozen_rows != 1:
        lark_api_call(
            "POST",
            f"/open-apis/sheets/v2/spreadsheets/{token}/sheets_batch_update",
            work_dir,
            body={"requests": [{"updateSheet": {"properties": {"sheetId": sid, "frozenRowCount": 1}}}]},
        )

    style_entries: list[dict] = [
        {
            "ranges": f"{sid}!A1:J1",
            "style": {"font": {"bold": True}, "backColor": "#D9E1F2", "hAlign": 1, "vAlign": 1},
        }
    ]
    if last_row >= 2:
        style_entries.extend(
            [
                {"ranges": f"{sid}!A2:J{last_row}", "style": {"backColor": "#FFFFFF"}},
                {"ranges": f"{sid}!D2:E{last_row}", "style": {"formatter": "#,##0.00"}},
                {"ranges": f"{sid}!J2:J{last_row}", "style": {"formatter": "@"}},
            ]
        )
        for row_idx in range(2, last_row + 1):
            if str(matrix[row_idx - 1][0]) != "成功":
                style_entries.append({"ranges": f"{sid}!A{row_idx}:J{row_idx}", "style": {"backColor": "#FFF1F0"}})

    for style_start in range(0, len(style_entries), 20):
        lark_api_call(
            "PUT",
            f"/open-apis/sheets/v2/spreadsheets/{token}/styles_batch_update",
            work_dir,
            body={"data": style_entries[style_start : style_start + 20]},
        )

    # Set column widths (best-effort; do not fail sync if sheet permissions/endpoint differ)
    for col_idx, width in enumerate(COL_WIDTHS):
        try:
            lark_api_call(
                "PUT",
                f"/open-apis/sheets/v2/spreadsheets/{token}/dimension_range",
                work_dir,
                body={
                    "dimension": {
                        "sheetId": sid,
                        "majorDimension": "COLUMNS",
                        "startIndex": col_idx + 1,
                        "endIndex": col_idx + 1,
                    },
                    "dimensionProperties": {"fixedSize": width},
                },
            )
        except Exception:
            break

    # Chunk value writes in batches of 400 rows
    chunk_size = 400
    for start in range(0, last_row, chunk_size):
        chunk = matrix[start : start + chunk_size]
        r_start = start + 1
        r_end = start + len(chunk)
        lark_api_call(
            "PUT",
            f"/open-apis/sheets/v2/spreadsheets/{token}/values",
            work_dir,
            body={"valueRange": {"range": f"{sid}!A{r_start}:J{r_end}", "values": chunk}},
        )

    # Readback verification
    readback_rows: list[list] = []
    for start in range(0, last_row, chunk_size):
        r_start = start + 1
        r_end = min(last_row, start + chunk_size)
        rb = lark_api_call(
            "GET",
            f"/open-apis/sheets/v2/spreadsheets/{token}/values/{sid}!A{r_start}:J{r_end}",
            work_dir,
            params={"valueRenderOption": "FormattedValue"},
        )
        readback_rows.extend(rb.get("data", {}).get("valueRange", {}).get("values", []))

    if len(readback_rows) != last_row:
        raise RuntimeError(f"Readback row count mismatch on {tab_title}: expected {last_row}, got {len(readback_rows)}")

    bad_contracts = []
    for idx in range(1, last_row):
        exp_c = str(matrix[idx][9] or "")
        got_c = str(readback_rows[idx][9] if len(readback_rows[idx]) > 9 and readback_rows[idx][9] is not None else "")
        if exp_c != got_c:
            bad_contracts.append((idx + 1, exp_c, got_c))
    if bad_contracts:
        raise RuntimeError(f"Contract precision mismatch on {tab_title}: {bad_contracts[:5]}")

    by_date = Counter(str(r.get("确认日期", "")) for r in records)
    by_status = Counter(str(r.get("交易状态", "")) for r in records)
    return {
        "title": tab_title,
        "sheet_id": sid,
        "data_rows": len(records),
        "verified_rows": len(readback_rows),
        "by_date": dict(sorted(by_date.items(), reverse=True)),
        "by_status": dict(by_status),
    }


def parse_sheet_spec(spec: str) -> tuple[str, int | None, list[Path]]:
    if "=" not in spec:
        raise ValueError(f"Invalid --sheet-spec {spec!r}; expected '<title>[:idx]=<path1[,path2...]>'")
    left, right = spec.split("=", 1)
    idx: int | None = None
    title = left
    if ":" in left:
        t_part, i_part = left.rsplit(":", 1)
        if i_part.isdigit():
            title = t_part
            idx = int(i_part)
    paths = [Path(p.strip()) for p in right.split(",") if p.strip()]
    if not paths:
        raise ValueError(f"No JSONL paths given in --sheet-spec {spec!r}")
    return title.strip(), idx, paths


def send_dm(email: str, text: str) -> dict:
    lark_api_dir = str(DEFAULT_LARK_API.parent)
    if lark_api_dir not in sys.path:
        sys.path.insert(0, lark_api_dir)
    import lark_api  # type: ignore

    tok = lark_api.tenant_token()
    addr, open_id = lark_api.resolve_open_id(tok, email)
    res = lark_api.request(
        "POST",
        "im/v1/messages",
        tok,
        {"receive_id_type": "open_id"},
        {
            "receive_id": open_id,
            "msg_type": "text",
            "content": json.dumps({"text": text}, ensure_ascii=False),
        },
    )
    if res.get("code") != 0:
        raise RuntimeError(f"Failed to send Feishu DM: {json.dumps(res, ensure_ascii=False)}")
    return {"email": addr, "open_id": open_id, "message_id": res.get("data", {}).get("message_id", "")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spreadsheet-token", required=True, help="Existing Feishu spreadsheet token")
    parser.add_argument(
        "--sheet-spec",
        action="append",
        required=True,
        help="Target worksheet spec: '<tab_title>[:<index>]=<jsonl1>[,<jsonl2>...]' (repeatable)",
    )
    parser.add_argument("--rename-spreadsheet", help="Optional new title for the spreadsheet")
    parser.add_argument("--deliver-email", help="Optional Feishu/Lark user email to send a DM summary")
    parser.add_argument("--dm-note", default="", help="Optional extra note appended to the DM message")
    parser.add_argument(
        "--work-dir",
        default=str(Path(__file__).resolve().parent / ".cache"),
        help="Scratch working directory for lark-cli @file calls (gitignored .cache recommended)",
    )
    parser.add_argument("--summary-json", help="Optional output path for structured sync summary JSON")
    args = parser.parse_args()

    work_dir = Path(args.work_dir).resolve()
    token = args.spreadsheet_token.strip()

    if args.rename_spreadsheet:
        lark_api_call(
            "PATCH",
            f"/open-apis/sheets/v3/spreadsheets/{token}",
            work_dir,
            body={"title": args.rename_spreadsheet},
        )

    tab_results = []
    for raw_spec in args.sheet_spec:
        title, idx, jsonl_paths = parse_sheet_spec(raw_spec)
        records = load_jsonl(jsonl_paths)
        res = sync_single_tab(token, title, records, idx, work_dir)
        tab_results.append(res)

    meta = lark_api_call("GET", f"/open-apis/sheets/v3/spreadsheets/{token}", work_dir)
    sp_info = meta.get("data", {}).get("spreadsheet", {})
    sp_url = sp_info.get("url") or f"https://feishu.cn/sheets/{token}"
    sp_title = sp_info.get("title", "")

    dm_res = None
    if args.deliver_email:
        lines = [
            f"【招行基金历史交易明细已更新】{sp_title}",
            f"电子表格链接：{sp_url}",
            "",
        ]
        for tr in tab_results:
            lines.append(f"- 工作表「{tr['title']}」：{tr['data_rows']} 笔（回读校验 {tr['verified_rows']} 行通过）")
            if tr["by_date"]:
                date_summary = ", ".join(f"{d}: {c}笔" for d, c in tr["by_date"].items())
                lines.append(f"  按确认日期：{date_summary}")
        if args.dm_note:
            lines.extend(["", args.dm_note])
        dm_res = send_dm(args.deliver_email, "\n".join(lines))

    summary = {
        "spreadsheet_token": token,
        "title": sp_title,
        "url": sp_url,
        "tabs": tab_results,
        "dm": dm_res,
    }
    if args.summary_json:
        Path(args.summary_json).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

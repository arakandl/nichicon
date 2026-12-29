#!/usr/bin/env python3
"""Zero-dependency CLI wrapper for the local Nichicon ESS-T3 REST API."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

DEFAULT_API_URL = "http://127.0.0.1:8100"

VENDOR_MODES = {
    "01": "売電モード",
    "02": "グリーンモード",
    "03": "蓄電池充電",
    "04": "強制放電",
    "05": "待機(全体停止)",
    "07": "EV系モード",
}

BATT_STATUS = {
    "42": "充電中",
    "43": "放電中",
    "44": "待機",
    "40": "その他",
}

QUEUE_STATUS = {
    "pending": "待機中",
    "executed": "実行済",
    "cancelled": "取消済",
    "expired": "期限切れ",
    "failed": "失敗",
}


def _parse_bool(val: str) -> bool:
    low = val.strip().lower()
    if low in ("true", "1", "yes", "on"):
        return True
    if low in ("false", "0", "no", "off"):
        return False
    raise argparse.ArgumentTypeError(f"Boolean expected (true/false), got {val!r}")


def _parse_json_obj(raw: str, name: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{name} must be a JSON object")
    return data


def _api_request(
    base_url: str,
    method: str,
    path: str,
    *,
    query: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> Any:
    url = base_url.rstrip("/") + path
    if query:
        filtered = {k: v for k, v in query.items() if v is not None}
        if filtered:
            url += "?" + urlencode(filtered)
    data = None
    headers: dict[str, str] = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        detail = raw
        try:
            err_obj = json.loads(raw)
            detail = str(err_obj.get("detail") or err_obj.get("error") or raw)
        except json.JSONDecodeError:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Connection failed ({url}): {exc.reason}") from exc


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _fmt_w(val: Any) -> str:
    return "-- W" if val is None else f"{round(float(val)):,} W"


def _fmt_pct(val: Any) -> str:
    return "--%" if val is None else f"{round(float(val))}%"


def _fmt_conditions(cond: dict[str, Any] | None) -> str:
    if not cond:
        return "時刻のみ"
    parts: list[str] = []
    if cond.get("ev_conn") == "43":
        parts.append("EV接続")
    elif cond.get("ev_conn") == "30":
        parts.append("EV未接続")
    if cond.get("ev_reconnected"):
        parts.append("EV再接続")
    for key, label, unit in (
        ("batt_soc_gte", "蓄電池SOC>=", "%"),
        ("batt_soc_lte", "蓄電池SOC<=", "%"),
        ("ev_soc_gte", "EV SOC>=", "%"),
        ("ev_soc_lte", "EV SOC<=", "%"),
        ("total_pv_w_gte", "PV>=", "W"),
        ("total_pv_w_lte", "PV<=", "W"),
        ("surplus_w_gte", "余剰>=", "W"),
        ("surplus_w_lte", "余剰<=", "W"),
    ):
        if key in cond and cond[key] is not None:
            parts.append(f"{label}{cond[key]}{unit}")
    if cond.get("batt_vendor_mode"):
        vm = str(cond["batt_vendor_mode"])
        parts.append(f"モード={VENDOR_MODES.get(vm, vm)}")
    return " / ".join(parts) if parts else "時刻のみ"


def _print_status(status: dict[str, Any], queue_data: dict[str, Any]) -> None:
    online = "オンライン" if status.get("online") else "通信異常"
    t = status.get("telemetry") or {}
    ts = t.get("ts_iso") or "--"
    mode_hex = t.get("batt_vendor_mode")
    mode_lbl = VENDOR_MODES.get(mode_hex, mode_hex or "--")
    print(f"状態: {online} ({ts}) | モード: {mode_lbl} (0xF0={mode_hex or '--'}, bDA={t.get('batt_mode_da') or '--'})")
    if status.get("last_error"):
        print(f"エラー: {status['last_error']}")

    gw = t.get("grid_w")
    if gw is None:
        grid_txt = "-- W"
    elif gw >= 0:
        grid_txt = f"売電 {_fmt_w(gw)}"
    else:
        grid_txt = f"買電 {_fmt_w(abs(gw))}"
    print(
        f"電力: PV合計 {_fmt_w(t.get('total_pv_w'))} (ESS {_fmt_w(t.get('pv_w'))} / 別系統 {_fmt_w(t.get('ext_pv_w'))})"
        f" | 負荷 {_fmt_w(t.get('load_w'))} | 系統 {grid_txt}"
    )

    bst = BATT_STATUS.get(t.get("batt_status"), "--")
    print(
        f"蓄電池: {_fmt_pct(t.get('batt_soc'))} ({bst}) {_fmt_w(t.get('batt_w'))}"
        f" | 下限 {t.get('batt_discharge_min_pct', '--')}% | SOH {t.get('batt_soh', '--')}%"
    )

    ev_conn = t.get("ev_conn")
    ev_locked = ev_conn == "43"
    ev_lim = status.get("ev_discharge_limit_w")
    if ev_locked:
        ev_kwh = f"{t['ev_rem_wh'] / 1000:.1f} kWh" if t.get("ev_rem_wh") is not None else "-- kWh"
        lim_txt = f"{ev_lim} W" if ev_lim is not None else "--"
        print(f"EV(V2H): 接続(ロック) {_fmt_pct(t.get('ev_soc'))} ({ev_kwh}) {_fmt_w(t.get('ev_w'))} | 放電上限(0xEC): {lim_txt}")
    else:
        conn_lbl = "解除/未接続" if ev_conn == "30" else f"不明({ev_conn or '--'})"
        print(f"EV(V2H): {conn_lbl}")

    gr = status.get("guardrails") or {}
    gr_parts = []
    for k, lbl in (
        ("batt_charge_max_pct", "蓄電池充電上限"),
        ("ev_charge_max_pct", "EV充電上限"),
        ("ev_discharge_min_pct", "EV放電下限"),
    ):
        item = gr.get(k) or {}
        st = f"ON {item.get('pct')}%/{item.get('action')}" if item.get("enabled") else f"OFF({item.get('pct')}%/{item.get('action')})"
        gr_parts.append(f"{lbl}:{st}")
    print("ガードレール: " + " | ".join(gr_parts))

    sbp = status.get("solar_batt_priority") or {}
    sbp_cfg = sbp.get("config") or {}
    sbp_st = sbp.get("state") or {}
    sbp_on = "ON" if sbp_cfg.get("enabled") else "OFF"
    print(f"太陽光・蓄電池優先充電: {sbp_on} | {sbp_st.get('reason') or '--'}")

    pc = status.get("peak_cut") or {}
    pc_cfg = pc.get("config") or {}
    pc_st = pc.get("state") or {}
    pc_on = f"ON (上限 {pc_cfg.get('max_grid_buy_w')} W / 高速 {pc_cfg.get('fast_poll_w')} W)" if pc_cfg.get("enabled") else "OFF"
    print(f"ピークカット: {pc_on} | {pc_st.get('reason') or '--'}")

    cmds = queue_data.get("commands") or []
    print(f"待機中予約: {len(cmds)}件")
    for c in cmds:
        nb = (c.get("not_before_iso") or "即時")[:16].replace("T", " ")
        exp = (c.get("expires_iso") or "-")[:16].replace("T", " ")
        print(f"  #{c['id']} [{nb}〜{exp}] ({_fmt_conditions(c.get('conditions'))}) {c['label']}")


def _print_queue(data: dict[str, Any]) -> None:
    cmds = data.get("commands") or []
    if not cmds:
        print("予約コマンドはありません。")
        return
    for c in cmds:
        st = QUEUE_STATUS.get(c.get("status"), c.get("status"))
        nb = (c.get("not_before_iso") or "即時")[:16].replace("T", " ")
        exp = (c.get("expires_iso") or "-")[:16].replace("T", " ")
        print(f"#{c['id']} [{st}] {nb}〜{exp} | 条件: {_fmt_conditions(c.get('conditions'))} | {c['action']} | {c['label']}")


def _print_weather(data: dict[str, Any]) -> None:
    loc = data.get("location_name") or ""
    issued = (data.get("issued_at") or "--")[:16].replace("T", " ")
    print(f"天気・日射予報 {loc} ({data.get('primary_source') or '--'} / 更新 {issued})")
    for d in data.get("daily") or []:
        print(
            f"  {d.get('date')}: 日射 {d.get('radiation_kwh_m2', '--')} kWh/m2"
            f" | 雲量 {d.get('cloud_daytime_pct', '--')}% | 日照 {d.get('sunshine_hours', '--')}h"
            f" | {d.get('temp_min_c', '--')}〜{d.get('temp_max_c', '--')}°C"
            f" | {d.get('jma_weather') or ''}"
        )


def _print_daily(data: dict[str, Any]) -> None:
    rows = data.get("daily") or []
    print(f"日次実績 ({len(rows)}日):")
    for r in rows[:14]:
        print(
            f"  {r.get('date_jst')}: 消費 {r.get('load_total_kwh', '--')}kWh"
            f" (昼{r.get('load_day_kwh', '--')}/夜{r.get('load_night_kwh', '--')})"
            f" | PV {r.get('pv_total_kwh', '--')}kWh | 売電 {r.get('grid_sell_kwh', '--')}kWh"
            f" | 気温 {r.get('temp_avg_c', '--')}°C | 湿度 {r.get('humidity_avg_pct', '--')}%"
        )
    trips = data.get("ev_trips") or []
    if trips:
        print(f"最近のEV外出 ({min(len(trips), 5)}件):")
        for tr in trips[:5]:
            dep = (tr.get("departed_iso") or "")[:16].replace("T", " ")
            ret = (tr.get("returned_iso") or "")[:16].replace("T", " ")
            print(
                f"  {dep}→{ret}: {tr.get('departed_soc')}%→{tr.get('returned_soc')}%"
                f" ({tr.get('used_wh')} Wh / {tr.get('away_minutes')} min)"
            )


def _print_logs(data: dict[str, Any]) -> None:
    rows = data.get("logs") or []
    if not rows:
        print("操作ログはありません。")
        return
    for r in rows:
        ts = (r.get("ts_iso") or "")[:19].replace("T", " ")
        mark = "OK" if r.get("ok") else "ERR"
        det = f" ({r['detail']})" if r.get("detail") else ""
        print(f"  {ts} [{mark}] {r.get('actor')} | {r.get('action')} | {r.get('before_val') or '-'} -> {r.get('after_val') or r.get('requested_val') or '-'}{det}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="CLI wrapper for local Nichicon ESS-T3 REST API")
    p.add_argument(
        "--api-url",
        default=os.environ.get("NICHICON_API_URL", DEFAULT_API_URL),
        help=f"API base URL (default: {DEFAULT_API_URL})",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("status", help="Show live status, guardrails, and pending queue")
    sp.add_argument("--json", action="store_true")

    sq = sub.add_parser("queue", help="Manage conditional command queue")
    qsub = sq.add_subparsers(dest="qcmd", required=True)

    sql = qsub.add_parser("list", help="List queued commands")
    sql.add_argument("--status", choices=["pending", "executed", "cancelled", "expired", "failed"])
    sql.add_argument("--limit", type=int, default=30)
    sql.add_argument("--json", action="store_true")

    sqa = qsub.add_parser("add", help="Enqueue a conditional command")
    sqa.add_argument("--label", required=True)
    sqa.add_argument("--action", required=True)
    sqa.add_argument("--params", required=True, help="JSON object")
    sqa.add_argument("--conditions", default="{}", help="JSON object")
    sqa.add_argument("--not-before", dest="not_before")
    sqa.add_argument("--expires-at", dest="expires_at")
    sqa.add_argument("--created-by", dest="created_by", default="assistant")
    sqa.add_argument("--json", action="store_true")

    sqc = qsub.add_parser("cancel", help="Cancel a pending command by ID")
    sqc.add_argument("id", type=int)
    sqc.add_argument("--json", action="store_true")

    sg = sub.add_parser("guardrail", help="Manage software SOC guardrails")
    gsub = sg.add_subparsers(dest="gcmd", required=True)
    sgs = gsub.add_parser("set", help="Update guardrails")
    sgs.add_argument("--json-body", dest="json_body", help="Full or partial JSON body for /api/guardrails")
    sgs.add_argument("--key", choices=["batt_charge_max_pct", "ev_charge_max_pct", "ev_discharge_min_pct"])
    sgs.add_argument("--enabled", type=_parse_bool)
    sgs.add_argument("--pct", type=int)
    sgs.add_argument("--action", choices=["ec_zero", "auto", "standby"])
    sgs.add_argument("--json", action="store_true")

    sm = sub.add_parser("mode", help="Switch battery schedule mode (0xF4)")
    sm.add_argument("target", choices=["green", "sell"])
    sm.add_argument("--json", action="store_true")

    sb = sub.add_parser("batt", help="Direct battery control (027D01:0xDA)")
    sb.add_argument("target", choices=["charge", "discharge", "standby", "auto"])
    sb.add_argument("--json", action="store_true")

    sbm = sub.add_parser("batt-min", help="Set battery discharge min %% (027D01:0xF2, 10%% steps)")
    sbm.add_argument("pct", type=int)
    sbm.add_argument("--json", action="store_true")

    se = sub.add_parser("ev", help="Direct EV/V2H control (027E01:0xDA)")
    se.add_argument("target", choices=["charge", "discharge", "standby", "auto"])
    se.add_argument("--json", action="store_true")

    ss = sub.add_parser("sbp", help="Configure solar surplus battery-priority charging")
    ss.add_argument("state", choices=["on", "off"])
    ss.add_argument("--target-soc", dest="target_soc", type=int)
    ss.add_argument("--start-w", dest="start_w", type=int)
    ss.add_argument("--stop-w", dest="stop_w", type=int)
    ss.add_argument("--margin-w", dest="margin_w", type=int)
    ss.add_argument("--max-w", dest="max_w", type=int)
    ss.add_argument("--ev-only", dest="ev_only", type=_parse_bool)
    ss.add_argument("--json", action="store_true")

    spc = sub.add_parser("peak-cut", help="Configure contract-capacity peak-cut throttling")
    spc.add_argument("state", choices=["on", "off"])
    spc.add_argument("--max-buy-w", dest="max_buy_w", type=int)
    spc.add_argument("--fast-poll-w", dest="fast_poll_w", type=int)
    spc.add_argument("--margin-w", dest="margin_w", type=int)
    spc.add_argument("--release-hold-sec", dest="release_hold_sec", type=int)
    spc.add_argument("--json", action="store_true")

    sw = sub.add_parser("weather", help="Show 7-day solar/weather forecast")
    sw.add_argument("--json", action="store_true")

    sd = sub.add_parser("daily", help="Show daily summary and recent EV trips")
    sd.add_argument("--days", type=int, default=14)
    sd.add_argument("--json", action="store_true")

    sl = sub.add_parser("logs", help="Show control/state-change logs")
    sl.add_argument("--limit", type=int, default=20)
    sl.add_argument("--json", action="store_true")

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    base_url = args.api_url

    try:
        if args.cmd == "status":
            status = _api_request(base_url, "GET", "/api/status")
            queue_data = _api_request(base_url, "GET", "/api/queue", query={"status": "pending", "limit": 20})
            if args.json:
                _print_json({"status": status, "pending_queue": queue_data.get("commands", [])})
            else:
                _print_status(status, queue_data)
            return 0

        if args.cmd == "queue":
            if args.qcmd == "list":
                data = _api_request(base_url, "GET", "/api/queue", query={"status": args.status, "limit": args.limit})
                if args.json:
                    _print_json(data)
                else:
                    _print_queue(data)
                return 0
            if args.qcmd == "add":
                payload: dict[str, Any] = {
                    "label": args.label,
                    "action": args.action,
                    "params": _parse_json_obj(args.params, "--params"),
                    "conditions": _parse_json_obj(args.conditions, "--conditions"),
                    "created_by": args.created_by,
                }
                if args.not_before:
                    payload["not_before"] = args.not_before
                if args.expires_at:
                    payload["expires_at"] = args.expires_at
                res = _api_request(base_url, "POST", "/api/queue", payload=payload)
                if args.json:
                    _print_json(res)
                else:
                    c = res["command"]
                    print(f"予約登録完了: #{c['id']} | {c['label']} ({c['action']})")
                return 0
            if args.qcmd == "cancel":
                res = _api_request(base_url, "POST", "/api/queue/cancel", payload={"id": args.id})
                if args.json:
                    _print_json(res)
                else:
                    print(f"予約取消完了: #{res['id']}")
                return 0

        if args.cmd == "guardrail" and args.gcmd == "set":
            if args.json_body:
                body = _parse_json_obj(args.json_body, "--json-body")
            elif args.key:
                entry: dict[str, Any] = {}
                if args.enabled is not None:
                    entry["enabled"] = args.enabled
                if args.pct is not None:
                    entry["pct"] = args.pct
                if args.action is not None:
                    entry["action"] = args.action
                if not entry:
                    raise ValueError("Specify at least one of --enabled, --pct, or --action")
                body = {args.key: entry}
            else:
                raise ValueError("Specify either --json-body or --key")
            res = _api_request(base_url, "POST", "/api/guardrails", payload=body)
            if args.json:
                _print_json(res)
            else:
                print("ガードレール更新完了:")
                _print_json(res.get("guardrails"))
            return 0

        if args.cmd == "mode":
            active_mode = 2 if args.target == "green" else 1
            res = _api_request(base_url, "POST", "/api/control/mode_schedule", payload={"active_mode": active_mode})
            if args.json:
                _print_json(res)
            else:
                print(f"運転モード切替完了: {args.target} ({res.get('detail') or ''})")
            return 0

        if args.cmd == "batt":
            res = _api_request(base_url, "POST", "/api/control/battery_mode", payload={"mode": args.target})
            if args.json:
                _print_json(res)
            else:
                print(f"蓄電池モード切替完了: {args.target} ({res.get('before')} -> {res.get('after')}, {res.get('detail') or ''})")
            return 0

        if args.cmd == "batt-min":
            res = _api_request(base_url, "POST", "/api/control/battery_discharge_min", payload={"pct": args.pct})
            if args.json:
                _print_json(res)
            else:
                print(f"蓄電池放電下限設定完了: {res.get('before')}% -> {res.get('after')}% ({res.get('detail') or ''})")
            return 0

        if args.cmd == "ev":
            res = _api_request(base_url, "POST", "/api/control/ev_mode", payload={"mode": args.target})
            if args.json:
                _print_json(res)
            else:
                print(f"EVモード切替完了: {args.target} ({res.get('before')} -> {res.get('after')}, {res.get('detail') or ''})")
            return 0

        if args.cmd == "sbp":
            body = {"enabled": args.state == "on"}
            for attr, key in (
                ("target_soc", "target_soc_pct"),
                ("start_w", "start_threshold_w"),
                ("stop_w", "stop_threshold_w"),
                ("margin_w", "margin_w"),
                ("max_w", "max_charge_w"),
                ("ev_only", "only_when_ev_connected"),
            ):
                val = getattr(args, attr)
                if val is not None:
                    body[key] = val
            res = _api_request(base_url, "POST", "/api/solar_batt_priority", payload=body)
            if args.json:
                _print_json(res)
            else:
                sbp = res.get("solar_batt_priority") or {}
                print(f"太陽光・蓄電池優先充電更新完了: enabled={sbp.get('config', {}).get('enabled')} ({sbp.get('state', {}).get('reason')})")
            return 0

        if args.cmd == "peak-cut":
            body = {"enabled": args.state == "on"}
            for attr, key in (
                ("max_buy_w", "max_grid_buy_w"),
                ("fast_poll_w", "fast_poll_w"),
                ("margin_w", "margin_w"),
                ("release_hold_sec", "release_hold_sec"),
            ):
                val = getattr(args, attr)
                if val is not None:
                    body[key] = val
            res = _api_request(base_url, "POST", "/api/peak_cut", payload=body)
            if args.json:
                _print_json(res)
            else:
                pc = res.get("peak_cut") or {}
                cfg = pc.get("config") or {}
                print(
                    f"ピークカット更新完了: enabled={cfg.get('enabled')}"
                    f" max={cfg.get('max_grid_buy_w')}W fast={cfg.get('fast_poll_w')}W"
                    f" ({pc.get('state', {}).get('reason')})"
                )
            return 0

        if args.cmd == "weather":
            data = _api_request(base_url, "GET", "/api/weather")
            if args.json:
                _print_json(data)
            else:
                _print_weather(data)
            return 0

        if args.cmd == "daily":
            data = _api_request(base_url, "GET", "/api/daily", query={"days": args.days})
            if args.json:
                _print_json(data)
            else:
                _print_daily(data)
            return 0

        if args.cmd == "logs":
            data = _api_request(base_url, "GET", "/api/logs", query={"limit": args.limit})
            if args.json:
                _print_json(data)
            else:
                _print_logs(data)
            return 0

    except (ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

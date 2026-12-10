#!/usr/bin/env python3
"""Read public Nowcoder ACM results and serve an ICPC Contest API event feed."""
import argparse
import hashlib
import json
import logging
import re
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.request import Request, urlopen

ORIGIN = "https://ac.nowcoder.com"
API = {"version": "2023-06", "version_url": "https://ccs-specs.icpc.io/2023-06/contest_api",
       "name": "Nowcoder", "provider": {"name": "Nowcoder bridge"}}
VERDICTS = {
    "AC": ("Accepted", True, False, ("答案正确", "通过", "Accepted")),
    "WA": ("Wrong Answer", False, True, ("答案错误", "Wrong Answer")),
    "TLE": ("Time Limit Exceeded", False, True, ("运行超时", "时间超限", "Time Limit Exceeded")),
    "MLE": ("Memory Limit Exceeded", False, True, ("内存超限", "内存超出限制", "Memory Limit Exceeded")),
    "RTE": ("Run-time Error", False, True, ("运行错误", "运行时错误", "段错误", "浮点错误",
                                          "非零返回", "Runtime Error", "Segmentation Fault")),
    "OLE": ("Output Limit Exceeded", False, True, ("输出超限", "输出超出限制", "Output Limit Exceeded")),
    "PE": ("Presentation Error", False, True, ("格式错误", "Presentation Error")),
    "CE": ("Compiler Error", False, False, ("编译错误", "Compile Error", "Compilation Error")),
    "JE": ("Judge Error", False, False, ("内部错误", "系统错误", "系统内部错误", "评测错误", "Judge Error")),
}
STATUS = {label.casefold(): code for code, (_, _, _, labels) in VERDICTS.items() for label in (*labels, code)}
PENDING = {"", "-", "--", "等待评测", "等待判题", "排队中", "评测中", "判题中", "正在评测",
           "提交成功", "已提交", "封榜", "已封榜", "pending", "judging", "running", "queueing"}


def stamp(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds")


def duration(ms):
    seconds, fraction = divmod(ms, 1000)
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}.{fraction:03}"


def ndjson(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


def contest_id(value):
    if value.isascii() and value.isdecimal():
        return value
    url = urlsplit(value)
    match = re.match(r"^/acm/contest/([0-9]+)(?:/|$)", url.path)
    if url.hostname == "ac.nowcoder.com" and match:
        return match[1]
    raise argparse.ArgumentTypeError("请输入牛客比赛 ID 或 ac.nowcoder.com 比赛链接")


def team_id(uid, is_team):
    return f"{'team' if is_team else 'user'}-{uid}"


class Nowcoder:
    def __init__(self, identifier):
        self.identifier = identifier
        self.next_request = 0
        self.observed = {}

    def get(self, path, **params):
        time.sleep(max(0, self.next_request - time.monotonic()))
        self.next_request = time.monotonic() + 0.25
        query = urlencode({"id": self.identifier, **params})
        request = Request(f"{ORIGIN}{path}?{query}", headers={
            "Accept": "application/json", "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{ORIGIN}/acm/contest/{self.identifier}", "User-Agent": "Mozilla/5.0",
        })
        with urlopen(request, timeout=12) as response:
            payload = json.load(response)
        if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
            raise ValueError(f"牛客 {path} 未返回可读数据，code={payload.get('code')}")
        return payload["data"]

    def pages(self, path, key, **params):
        first = self.get(path, page=1, **params)
        basic = first["basicInfo"]
        rows = first[key]
        for page in range(2, basic["pageCount"] + 1):
            rows.extend(self.get(path, page=page, **params)[key])
        return rows, basic

    def submissions(self, problems):
        path = "/acm-heavy/acm/contest/status-list"
        params = {"contestTypeList": "contest", "pageSize": 50}
        rows, basic = self.pages(path, "data", **params)
        indexed = self.index_submissions(rows, basic)
        if basic["statusCount"] < 200:
            return indexed

        found = {}
        for pid in problems:
            chunk, basic = self.pages(path, "data", problemIdFilter=pid, **params)
            indexed = self.index_submissions(chunk, basic)
            if basic["statusCount"] >= 200:
                # A complete earlier poll can fill the older part of a capped window if
                # the two windows overlap. Otherwise the public history has a gap.
                earlier = {sid: row for sid, row in self.observed.items()
                           if str(row["problemId"]) == pid}
                if earlier.keys().isdisjoint(indexed):
                    raise ValueError(f"题目 {problems[pid]['label']} 的公开提交达到检索上限（200 条），"
                                     "此前没有连续记录可回填；请使用牛客主办方的「导出滚榜数据」")
                indexed = earlier | indexed
            found.update(indexed)
        return found

    @staticmethod
    def index_submissions(rows, basic):
        result = {str(row["submissionId"]): row for row in rows}
        if len(result) != basic["statusCount"]:
            raise ValueError("牛客分页返回了重复或缺失的提交，请重试")
        return result

    def snapshot(self, override_freeze):
        info = self.get("/acm/contest/contest-info")
        settings = info["settingInfo"]
        if info["type"] not in (0, 1):
            raise ValueError("此桥接器支持 ACM 罚时赛制")
        if settings.get("forceOnlyMyStatusFilter") or not info.get("rankingVisible"):
            raise ValueError("比赛设置限制公开逐条提交或排行榜")
        start, end = info["startTime"], info["endTime"]
        now = time.time_ns() // 1_000_000
        if start >= end:
            raise ValueError("牛客比赛时间无效")
        freeze = 0
        if settings.get("needRankFrozen"):
            freeze = int(settings.get("rankFrozenMillisecond") or
                         (settings.get("rankFrozenMinute") or 0) * 60_000)
        thaw = end + int(settings.get("rankEndFrozenMillisecond") or 0)
        frozen = freeze > 0 and end - freeze <= now < thaw
        finished = bool(info.get("isFinished")) and now >= end and not frozen
        freeze_duration = override_freeze * 60_000 if override_freeze is not None else freeze
        if not 0 <= freeze_duration < end - start:
            raise ValueError("封榜时长必须小于比赛时长")
        if override_freeze is not None and not finished:
            raise ValueError("--freeze-minutes 仅适用于已公开完整结果的历史比赛")

        problem_data = self.get("/acm/contest/problem-list").get("data", [])
        problems = {str(row["problemId"]): {
            "id": str(row["problemId"]), "ordinal": ordinal, "label": row["index"], "name": row["title"],
        } for ordinal, row in enumerate(problem_data)}
        if not problems:
            raise ValueError("牛客暂未开放题目列表")
        ranks, basic = self.pages("/acm-heavy/acm/contest/real-time-rank-data", "rankData",
                                  rankScope="OFFICIAL", onlyContestRank="true", limit=5000)
        if basic["rankType"] != "ICPC":
            raise ValueError(f"不支持牛客排名规则 {basic['rankType']}")
        if basic["rankCount"] >= 5000:
            raise ValueError("牛客公开榜达到同步上限（5000 队）")
        teams = {}
        for row in ranks:
            if row.get("violation") or row.get("participationType") == "STAR":
                continue
            identifier = team_id(row["uid"], row.get("team"))
            name = row.get("teamName") or row.get("userName") or identifier
            teams[identifier] = {"id": identifier, "name": name, "display_name": name, "group_ids": []}
        by_id = {}
        if now >= start:
            by_id = self.submissions(problems)

        penalty = re.search(r"每次罚时[（(]默认为(\d+)分钟", info.get("rankTypeInfo", ""))
        penalty = int(penalty[1]) if penalty else 20
        contest = {"id": f"nowcoder-{self.identifier}", "name": info["name"], "formal_name": info["name"],
                   "start_time": stamp(start), "duration": duration(end - start),
                   "penalty_time": duration(penalty * 60_000), "scoreboard_type": "pass-fail"}
        state = {}
        if now >= start:
            state["started"] = stamp(start)
        if freeze_duration:
            contest["scoreboard_freeze_duration"] = duration(freeze_duration)
            if now >= end - freeze_duration:
                state["frozen"] = stamp(end - freeze_duration)
        if now >= end:
            state["ended"] = stamp(end)
        if finished and freeze_duration:
            state["thawed"] = stamp(thaw)

        languages, submissions, judgements = {}, {}, {}
        for sid, row in sorted(by_id.items(), key=lambda pair: (pair[1]["submitTime"], int(pair[0]))):
            submitted = row["submitTime"]
            if not start <= submitted <= end:
                continue
            pid = str(row["problemId"])
            if pid not in problems:
                raise ValueError(f"提交 {sid} 对应的题目未出现在公开题目列表")
            tid = team_id(row["userId"], row.get("isTeam"))
            if tid not in teams:
                name = row.get("teamName") or row.get("userName") or tid
                teams[tid] = {"id": tid, "name": name, "display_name": name, "group_ids": [], "hidden": True}
            language = row.get("languageCategoryName") or row.get("language") or "Unknown"
            lid = "lang-" + hashlib.sha256(language.encode()).hexdigest()[:12]
            languages[lid] = {"id": lid, "name": language, "extensions": []}
            relative = duration(submitted - start)
            submitted_at = stamp(submitted)
            submissions[sid] = {"id": sid, "language_id": lid, "problem_id": pid, "team_id": tid,
                                "time": submitted_at, "contest_time": relative}
            status = (row.get("statusMessage") or "").strip().casefold()
            if (frozen and submitted >= end - freeze) or status in PENDING:
                continue
            verdict = STATUS.get(status)
            if verdict is None:
                if finished:
                    raise ValueError(f"提交 {sid} 的评测结果无法识别：{status!r}")
                logging.warning("提交 %s 的评测结果无法识别：%r", sid, status)
                continue
            judgements[sid] = {"id": sid, "submission_id": sid, "judgement_type_id": verdict,
                               "start_time": submitted_at, "end_time": submitted_at,
                               "start_contest_time": relative, "end_contest_time": relative}

        if finished:
            for row in ranks:
                tid = team_id(row["uid"], row.get("team"))
                if tid not in teams or teams[tid].get("hidden"):
                    continue
                for score in row.get("scoreList", []):
                    if score.get("accepted"):
                        sid = str(score.get("submissionId"))
                        if (judgements.get(sid, {}).get("judgement_type_id") != "AC"
                                or submissions[sid]["team_id"] != tid):
                            raise ValueError(f"正式榜的通过记录 {sid} 未出现在公开提交中")
            if len(judgements) != len(submissions):
                raise ValueError("仍有提交未判完或判题结果未公开，无法生成完整滚榜")
            state["finalized"] = stamp(max(end, thaw))
            state["end_of_updates"] = stamp(max(end, thaw))

        types = {key: {"id": key, "name": values[0], "solved": values[1], "penalty": values[2]}
                 for key, values in VERDICTS.items()}
        self.observed = by_id
        return finished, {
            "contests": {contest["id"]: contest}, "judgement-types": types, "languages": languages,
            "problems": problems, "teams": teams, "submissions": submissions,
            "judgements": judgements, "state": {"": state},
        }


class Feed:
    def __init__(self):
        self.generation = str(time.time_ns())
        self.changed = threading.Condition()
        self.objects = {}
        self.events = []

    def update(self, objects):
        with self.changed:
            for kind, entries in objects.items():
                previous = self.objects.get(kind, {})
                for key, obj in entries.items():
                    if previous.get(key) != obj:
                        self.add(kind, key, obj)
                # Missing upstream rows can be caused by concurrent pagination. Keep previously
                # observed objects and only remove judgements for still-visible submissions.
                if kind == "judgements":
                    for key in previous.keys() - entries.keys():
                        if key in objects["submissions"]:
                            self.add(kind, key, None)
                        else:
                            entries[key] = previous[key]
                elif kind in ("teams", "submissions", "languages"):
                    for key in previous.keys() - entries.keys():
                        entries[key] = previous[key]
            self.objects = objects
            self.changed.notify_all()

    def add(self, kind, key, obj):
        event = {"token": f"{self.generation}-{len(self.events) + 1}", "type": kind,
                 "id": key or None, "data": obj}
        self.events.append(ndjson(event))

    def write_package(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "event-feed.ndjson"
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(b"".join(self.events))
        temporary.replace(target)
        return target


def handler(feed, name):
    class ContestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            url = urlsplit(self.path)
            root = f"/api/contests/{name}"
            if url.path == root + "/event-feed":
                self.stream(parse_qs(url.query).get("since_token", [""])[0])
                return
            objects = feed.objects
            if url.path in ("/api", "/api/"):
                body = API
            elif url.path == "/api/contests":
                body = list(objects.get("contests", {}).values())
            elif url.path.rstrip("/") == root:
                body = objects.get("contests", {}).get(name)
            elif url.path.startswith(root + "/"):
                kind, _, identifier = url.path[len(root) + 1:].partition("/")
                entries = objects.get(kind)
                body = None if entries is None else (
                    entries.get(identifier) if identifier or kind == "state" else list(entries.values()))
            else:
                body = None
            if body is None:
                self.send_error(404)
                return
            payload = ndjson(body)
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("X-Nowcoder-Feed-Instance", feed.generation)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def stream(self, token):
            index = 0
            if token:
                match = re.fullmatch(re.escape(feed.generation) + r"-(\d+)", token)
                if not match or int(match[1]) > len(feed.events):
                    self.send_error(400, "Expired event-feed token")
                    return
                index = int(match[1])
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            self.connection.settimeout(20)
            try:
                while True:
                    with feed.changed:
                        feed.changed.wait_for(lambda: len(feed.events) > index, timeout=8)
                        batch = feed.events[index:]
                        index += len(batch)
                    self.wfile.write(b"".join(batch) if batch else b"\n")
            except OSError:
                return

        def log_message(self, _format, *_args):
            pass

    return ContestHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contest", type=contest_id)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--interval", type=float, default=12, help="同步间隔秒数，最少 5 秒")
    parser.add_argument("--once", action="store_true", help="导出赛后文件后退出")
    parser.add_argument("--freeze-minutes", type=int, help="为历史比赛设置演示封榜时长")
    parser.add_argument("--output", type=Path, help="赛后输出目录")
    args = parser.parse_args()
    if args.interval < 5:
        parser.error("--interval 最少为 5 秒")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    name = "nowcoder-" + args.contest
    output = args.output or Path(__file__).parent / "data" / (
        f"{name}-freeze{args.freeze_minutes}" if args.freeze_minutes is not None else name)
    upstream = Nowcoder(args.contest)
    feed = Feed()
    finished, snapshot = upstream.snapshot(args.freeze_minutes)
    feed.update(snapshot)

    def status(done, objects):
        logging.info("%s：%s 名正式参赛者，%s 条提交，%s 条已判",
                     name, sum(not obj.get("hidden") for obj in objects["teams"].values()),
                     len(objects["submissions"]), len(objects["judgements"]))
        if done:
            logging.info("Resolver 文件 %s", feed.write_package(output))

    status(finished, snapshot)
    if args.once:
        if not finished:
            parser.error("--once 需要比赛结束且判题结果已公开")
        return

    def poll():
        while True:
            time.sleep(args.interval)
            try:
                done, objects = upstream.snapshot(args.freeze_minutes)
                count = len(feed.events)
                feed.update(objects)
                if count != len(feed.events) or done:
                    status(done, objects)
                if done:
                    return
            except (OSError, ValueError, KeyError, TypeError) as error:
                logging.warning("同步失败，保留上次数据并重试：%s", error)

    with ThreadingHTTPServer(("127.0.0.1", args.port), handler(feed, name)) as server:
        logging.info("Presenter 源 http://127.0.0.1:%s/api/contests/%s", args.port, name)
        if not finished:
            threading.Thread(target=poll, daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(str(error)) from None

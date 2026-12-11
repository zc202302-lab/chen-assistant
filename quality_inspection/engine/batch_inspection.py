"""Read and analyze platform text within the customer service interval."""

import json
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

from audit import ROOT, analyze, write_json
WINDOW_TITLE = "营业厅质检文字分析"


LIST_URL = "https://kk.cxkfwn.com:51443/client/crud/voiceQualityInspection/inspectionRecord/list"
LIST_ROUTE = re.compile(r"/inspectionRecord/list(?:[?#].*)?$")
DETAIL_ROUTE = re.compile(r"/inspectionRecord/show(?:[?#].*)?$")
RULE = "业务办理推诿"
FOCUS_RULES = ("业务办理推诿", "引导到10086")
CLOCK = r"\d{2}:\d{2}:\d{2}"
RECORD_ID = re.compile(r"QA\d+")
from storage_paths import RESULTS, STATE


def clock_seconds(value):
    hours, minutes, seconds = map(int, value.split(":"))
    if hours > 23 or minutes > 59 or seconds > 59:
        raise ValueError(f"无效的平台时间 {value}")
    return hours * 3600 + minutes * 60 + seconds


def clock_text(seconds):
    seconds %= 86400
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def recording_windows(service, hits, before, after):
    if not all(math.isfinite(x) and x >= 0 for x in (before, after)) or before + after == 0:
        raise ValueError("触发前后须为非负时长，合计必须大于 0。")
    windows = {}
    for hit in sorted(hits):
        if not service.contains(hit):
            raise ValueError("触发时间不在该客户服务范围内。")
        offset = (clock_seconds(hit) - clock_seconds(service.start)) % 86400
        begin = max(0, offset - before)
        finish = min(service.seconds, offset + after)
        if begin == finish:
            continue
        window = Service(service.number, clock_text(clock_seconds(service.start) + begin),
                         clock_text(clock_seconds(service.start) + finish))
        windows.setdefault(window, set()).add(hit)
    return list(windows.items())


@dataclass(frozen=True)
class Service:
    number: int
    start: str
    end: str

    @property
    def seconds(self):
        return (clock_seconds(self.end) - clock_seconds(self.start)) % 86400

    def contains(self, hit):
        return (clock_seconds(hit) - clock_seconds(self.start)) % 86400 < self.seconds


def platform_clock(row, *, round_up=False):
    value = row.get("startTime")
    if isinstance(value, str):
        found = re.search(CLOCK, value)
        if found:
            clock_seconds(found[0])
            return found[0]
    timestamp = row.get("startTimestamp")
    if isinstance(timestamp, str) and re.fullmatch(r"\d{10,13}(?:\.\d+)?", timestamp):
        timestamp = float(timestamp)
    if isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool):
        seconds = timestamp / 1000 if timestamp > 100000000000 else timestamp
        if round_up:seconds=math.ceil(seconds)
        return datetime.fromtimestamp(seconds, timezone(timedelta(hours=8))).strftime("%H:%M:%S")
    raise RuntimeError("平台发言缺少有效的时间，已停止分析。")






class Platform:
    def __init__(self, page, record_no=None):
        self.page = page
        self.record_no = record_no
        self.background_record = False
        self.focus_rules = FOCUS_RULES
        self.cancelled = lambda: False
        self.query_history = []
        self.trigger_details = {}
        self.query_filters = None
        self.service_catalog={}

    def same_site(self):
        if urlsplit(self.page.url).netloc != urlsplit(LIST_URL).netloc:
            raise RuntimeError("页面离开了质检站点，请在专用 Chrome 窗口重新登录。")
        if self.requires_login():
            raise RuntimeError("质检会话已过期。请在专用 Chrome 窗口重新登录后运行。")

    def requires_login(self):
        from platform_login import is_login_page
        return is_login_page(self.page) or self.page.get_by_text(
            "登录过期，请重新登录", exact=True,
        ).is_visible()

    def open_list(self):
        if LIST_ROUTE.search(self.page.url) or self.requires_login():
            return
        self.same_site()
        saved_tab=self.page.get_by_text('质检结果列表',exact=True).filter(visible=True)
        if saved_tab.count():
            saved_tab.first.click(timeout=5000)
            self.page.wait_for_url(LIST_ROUTE,timeout=12000)
            return
        entry=self.page.get_by_text("AI语音质检",exact=True).filter(visible=True).first
        if not entry.is_visible():
            menu=self.page.get_by_text("智能管理",exact=True).filter(visible=True).first
            if menu.is_visible():menu.click()
        if entry.is_visible():
            entry.click()
            self.page.wait_for_url(LIST_ROUTE,timeout=12000)
            return
        # The server does not serve deep routes directly. Stay in the loaded SPA
        # and use its router, preserving the logged-in session and list filters.
        routed = self.page.evaluate("""async () => {
            const root = document.getElementById('app');
            const router = root?.__vue__?.$router;
            if (!router || typeof router.push !== 'function') return false;
            try {
                await router.push('/crud/voiceQualityInspection/inspectionRecord/list');
            } catch (error) {
                if (error?.name !== 'NavigationDuplicated') throw error;
            }
            return true;
        }""")
        if routed:
            self.page.wait_for_url(LIST_ROUTE, timeout=12000)
            return
        tab = self.page.get_by_role("tab", name="质检结果列表", exact=False).filter(visible=True)
        back = self.page.get_by_role("button", name="返回", exact=True).filter(visible=True)
        for control in (back, tab):
            if control.first.is_visible():
                control.first.click(timeout=5000)
                self.page.wait_for_url(LIST_ROUTE, timeout=12000)
                return
        raise RuntimeError("找不到现有网页的质检列表入口，请展开浏览器窗口后重试。")

    def wait_for_list(self, progress, cancelled):
        filters = self.page.locator(
            ".el-select__tags:visible, .el-select__selected-item:visible, "
            "option:checked, [role=option][aria-selected=true]:visible",
        )
        search = self.page.get_by_role("button", name="搜索", exact=True).filter(visible=True).first
        last_message = None
        navigation_started = False
        auto_login_attempted = False
        saw_login = self.requires_login()
        while not cancelled() and not self.page.is_closed():
            if self.requires_login():
                saw_login = True
                if not auto_login_attempted:
                    auto_login_attempted = True
                    from platform_login import attempt_login
                    if attempt_login(self.page, LIST_URL, progress, cancelled):
                        navigation_started = False
                        continue
                message = "请在当前 Chrome 登录质检平台。登录后客户端会继续。"
            elif LIST_ROUTE.search(self.page.url):
                if search.is_visible():
                    return
                message = "请在质检网页选择查询范围和「业务办理推诿」，客户端会自动搜索。"
            elif not navigation_started and (
                DETAIL_ROUTE.search(self.page.url)
                or urlsplit(self.page.url).path.rstrip("/") == "/client/wel/home"
                or self.page.get_by_text("AI语音质检", exact=True).filter(visible=True).first.is_visible()
            ):
                self.same_site()
                navigation_started = True
                self.open_list()
                continue
            else:
                message = "等待质检平台进入结果列表。可在当前网页点击「AI语音质检」。"
            if message != last_message:
                progress(message)
                last_message = message
            self.page.wait_for_timeout(300)
        if self.page.is_closed():
            raise RuntimeError("质检标签页已关闭。请在 Chrome 打开质检网页后再执行。")
        raise BatchCancelled

    def submit_list_query(self):
        # networkidle may occur before the site's debounced search starts.
        # Wait for the actual list API response instead.
        self.same_site()
        search = self.wait_visible(self.page.get_by_role("button", name="搜索", exact=True), "等待列表搜索按钮")
        with self.page.expect_response(
            lambda response: urlsplit(response.url).path.endswith("/reqvoice/checkRecordList")
            and response.request.method.upper() == "POST", timeout=45000,
        ) as pending:
            search.click()
        response = pending.value
        response.finished()
        self.same_site()
        payload = response.json()
        if response.status != 200 or not isinstance(payload, dict) or payload.get("code") != 200:
            raise RuntimeError("平台列表查询失败，请检查当前筛选条件或登录状态。")
        self.page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")

    def list_rows(self):
        self.same_site()
        details = self.page.get_by_role("button", name="详情", exact=True).filter(visible=True)
        empty = self.page.get_by_text("暂无数据", exact=True).filter(visible=True)
        for _ in range(48):
            masks = self.page.locator(".el-loading-mask:visible")
            if not masks.count():
                ids = self.page.locator("tbody tr:visible td:first-child:visible").all_text_contents()
                records = list(dict.fromkeys(
                    record for value in ids if RECORD_ID.fullmatch(record := "".join(value.split()))
                ))
                if records and details.count() == len(records):
                    return records
                if not details.count() and empty.count():
                    return []
            self.page.wait_for_timeout(250)
        self.same_site()
        raise RuntimeError("质检列表尚未渲染完整，已停止本次任务，请稍后重试。")

    def open_record(self, record):
        from playwright.sync_api import TimeoutError as BrowserTimeout

        self.same_site()
        records = self.list_rows()
        details = self.page.get_by_role("button", name="详情", exact=True)
        # The site's fixed operation column is rendered as a separate table.
        if record not in records or details.count() != len(records):
            raise RuntimeError("质检编号与详情操作列无法一一对应，已停止打开该条记录。")
        identity=self.page.evaluate("""record=>{
          const clean=s=>(s||'').replace(/\\s+/g,'');
          for(const table of document.querySelectorAll('.el-table,table')){
            const headers=[...table.querySelectorAll('.el-table__header-wrapper th,thead th')].map(x=>clean(x.innerText));
            if(!headers.includes('所属组织')&&!headers.includes('所在门店'))continue;
            for(const row of table.querySelectorAll('tbody tr')){
              const cells=[...row.querySelectorAll('td')];
              if(!cells.some(x=>clean(x.innerText)===record))continue;
              const value=label=>{const cell=cells[headers.indexOf(label)];return cell?(cell.querySelector('[title]')?.getAttribute('title')||cell.innerText||'').trim():''};
              return {organization:value('所属组织'),store:value('所在门店')};
            }
          }return {};
        }""",record)
        self.record_identity={k:v for k,v in (identity.items() if isinstance(identity,dict) else []) if k in ('organization','store') and isinstance(v,str) and v.strip()}
        if self.record_identity:
            write_json(getattr(self,'result_root',RESULTS)/record/'记录信息.json',{'record':record,'record_metadata':self.record_identity})
        details.nth(records.index(record)).click()
        try:
            self.page.wait_for_url(DETAIL_ROUTE)
            self.wait_visible(self.page.get_by_text("匹配的质检规则", exact=True), "等待详情页的质检规则区")
        except BrowserTimeout as error:
            self.same_site()
            raise RuntimeError("打开详情失败，页面没有跳转到质检结果详情。") from error
        self.same_site()
        self.record_no = record
        self.trigger_details = {}

    def wait_visible(self, locator, stage, *, timeout=12000):
        from playwright.sync_api import TimeoutError as BrowserTimeout

        expired = self.page.get_by_text("登录过期，请重新登录", exact=True)
        detail = locator.filter(visible=True).first
        try:
            detail.or_(expired.filter(visible=True)).first.wait_for(timeout=timeout)
        except BrowserTimeout as error:
            self.same_site()
            raise RuntimeError(f"{stage}超时。") from error
        self.same_site()
        return detail





    def inspect_hits(self):
        """Read hit positions and service boundaries through the same first-party APIs."""
        rules = self.platform_request("getCheckRuleList", {})
        detection = self.platform_request("getServiceDetectInfo", {})
        diagnostic = {"record": self.record_no, "rules": rules, "services": detection, "positions": []}
        path = getattr(self,"result_root",RESULTS) / self.record_no / "平台定位信息.json"
        write_json(path, diagnostic)
        if not isinstance(rules, list) or not isinstance(detection, dict):
            raise RuntimeError("平台触发规则或服务边界格式无效，已保存定位信息。")
        if detection.get("recordNo") != self.record_no:
            raise RuntimeError("平台服务边界编号与任务不一致，已停止定位。")
        selected = [rule for rule in rules if rule.get("checkRuleName") in self.focus_rules]
        positions = []
        for rule in selected:
            count = rule.get("triggerNum")
            if type(count) is not int or not 0 <= count <= 1000:
                raise RuntimeError("平台触发次数无效，已停止定位。")
            positions.extend((rule, index) for index in range(1, count + 1))
        if not positions:
            return {}, []
        raw_services = detection.get("serviceInfos")
        if not isinstance(raw_services, list) or detection.get("serviceTimes") != len(raw_services):
            raise RuntimeError("平台服务边界条数不完整，已保存定位信息。")
        services = [];precise_bounds={}
        for index, item in enumerate(raw_services, 1):
            begin, finish = item.get("serviceStart"), item.get("serviceEnd")
            if not isinstance(begin, dict) or not isinstance(finish, dict):
                raise RuntimeError("平台服务缺少开始或结束标记，已保存定位信息。")
            start = platform_clock({"startTimestamp": begin.get("startTime")})
            end = platform_clock({"startTimestamp": finish.get("endTime")},round_up=True)
            services.append(Service(index, start, end))
            def epoch(value):
                value=float(value)
                return value/1000 if value>100000000000 else value
            precise_bounds[index]=(epoch(begin['startTime']),epoch(finish['endTime']))
        self.service_catalog={service.number:service for service in services}
        found, unresolved = {}, []
        self.trigger_details = {}
        for rule, index in positions:
            position = self.platform_request("getTriggerAndActInfo", {
                "checkRuleId": rule["checkRuleId"], "orderNum": index,
                "queryType": 1, "isTrigger": True, "isAct": False,
            })
            diagnostic["positions"].append({"rule": rule["checkRuleName"], "position": position})
            write_json(path, diagnostic)
            if not isinstance(position, dict):
                raise RuntimeError("平台触发位置返回无效，已停止定位。")
            hit = platform_clock({"startTimestamp": position.get("startTime")})
            matches = position.get("triggerAndActInfos") or []
            words = [item["matchWord"] for item in matches
                     if isinstance(item, dict) and item.get("type") == 1 and isinstance(item.get("matchWord"), str)]
            word = position.get("word")
            if not words and isinstance(word, str) and word:
                words = [word]
            previous = self.trigger_details.get(hit, {}).get("keywords", [])
            self.trigger_details[hit] = {
                "time": hit, "keywords": list(dict.fromkeys([*previous, *words])),
                "source_text": position.get("content") or "",
                "platform_id": position.get("detailId"),
                "rules": [*self.trigger_details.get(hit, {}).get("rules", []),
                          {"id": rule["checkRuleId"], "name": rule["checkRuleName"], "index": index}],
            }
            hit_epoch=epoch(position['startTime'])
            choices = [service for service in services if precise_bounds[service.number][0]<=hit_epoch<precise_bounds[service.number][1]]
            if len(choices) != 1:
                unresolved.append({"hit_index": index, "time": hit, "reason": "触发点无法唯一对应客户服务边界"})
                continue
            found.setdefault(choices[0], set()).add(hit)
        return found, unresolved




    def query_dialogue(self, window):
        """Read an explicit interval without changing any page controls."""
        params = {
            "recordNo": self.record_no, "startTime": window.start, "endTime": window.end,
            "num": 50, "keyword": None, "isStaff": None, "personName": "",
            "isFilter": False, "isGoldenTalk": False,
        }
        data = self.platform_request("detailSearch", params)
        if not isinstance(data, dict):
            raise RuntimeError("平台文字查询没有返回有效数据，已停止分析。")
        records = data.get("recordDetailList")
        if isinstance(records, list):
            self.query_history.append({
                "transport": "platform_axios_v1", "record": self.record_no,
                "start": window.start, "end": window.end,
                "total": data.get("total"), "returned": len(records),
                "first": platform_clock(records[0]) if records else None,
                "last": platform_clock(records[-1]) if records else None,
            })
        return data

    def platform_request(self, endpoint, params):
        if self.cancelled():
            raise BatchCancelled
        if endpoint not in {"detailSearch", "getCheckRuleList", "getServiceDetectInfo", "getTriggerAndActInfo", "checkRecordDetailGetByRecordNo", "checkRecordVoiceUrl"}:
            raise ValueError("不支持的平台只读接口")
        self.same_site()
        if self.background_record:
            if not self.record_no or not RECORD_ID.fullmatch(self.record_no):
                raise RuntimeError("重试任务缺少有效质检编号。")
        else:
            visible_records = set()
            for _ in range(20):
                if self.cancelled():
                    raise BatchCancelled
                visible_records = set(RECORD_ID.findall(self.page.locator("body").inner_text()))
                if self.record_no is None and len(visible_records) == 1:
                    self.record_no = next(iter(visible_records))
                if self.record_no and visible_records == {self.record_no}:
                    break
                self.page.wait_for_timeout(250)
            if not self.record_no or visible_records != {self.record_no}:
                raise RuntimeError(f"当前详情页质检编号与任务不一致，已停止读取，避免串单（任务 {self.record_no}，"
                                   f"页面 {','.join(sorted(visible_records)) or '尚未显示'}）。")
            if not DETAIL_ROUTE.search(self.page.url):
                raise RuntimeError("平台文字接口仅在当前质检详情页读取。")
        params = {**params, "recordNo": self.record_no}
        response = self.page.evaluate("""async ({params, endpoint}) => {
            if (typeof window.axios !== 'function' || !window.axios.interceptors) {
                throw new Error('平台请求组件未就绪，请等待详情页加载完成');
            }
            // Reuse the website's own authentication/encryption interceptors.
            // Do not read, copy, persist, or log login credentials.
            const response = await window.axios({
                url: '/webAPI/reqvoice/' + endpoint, method: 'post',
                data: params, encryptFlag: true, timeout: 45000,
                headers: {'Content-Type': 'application/json'},
            });
            if (!response || typeof response.status !== 'number') {
                throw new Error('平台会话或文字查询无有效响应，请检查登录状态');
            }
            return {status: response.status, payload: response.data};
        }""", {"params": params, "endpoint": endpoint})
        self.same_site()
        if response["status"] != 200:
            raise RuntimeError(f"平台文字查询失败（HTTP {response['status']}），请稍后重试。")
        payload = response.get("payload")
        if not isinstance(payload, dict):
            raise RuntimeError("平台文字查询返回格式无效，请稍后重试。")
        if payload.get("code") != 200:
            raise RuntimeError(f"平台文字查询失败：{payload.get('msg', '未知错误')}")
        return payload.get("data")

    def capture_original_audio(self, window, destination):
        import importlib
        import audio_evidence
        capture_audio = importlib.reload(audio_evidence).capture_audio
        detail = self.platform_request("checkRecordDetailGetByRecordNo", {})
        if not isinstance(detail, dict):
            raise RuntimeError("平台没有返回原声所需的基本信息。")
        if detail.get("recordNo") != self.record_no:
            raise RuntimeError("原声基本信息编号与复核任务不一致。")
        from record_identity import record_identity
        self.record_identity={**{k:v for k,v in record_identity(detail).items() if v},**getattr(self,'record_identity',{})}
        root=getattr(self,'result_root',RESULTS)
        write_json(root/self.record_no/'记录信息.json',{'record':self.record_no,'record_metadata':self.record_identity})
        date = str(detail.get("recordDate", ""))[:10]
        begin = datetime.fromisoformat(date + "T" + window.start).replace(tzinfo=timezone(timedelta(hours=8)))
        finish = begin + timedelta(seconds=window.seconds)
        params = {key: detail[key] for key in ("deviceId", "deviceMac", "stationId", "staffId", "recordDate") if key in detail}
        params.update(startTimeStamp=int(begin.timestamp()*1000), endTimeStamp=int(finish.timestamp()*1000))
        sources = self.platform_request("checkRecordVoiceUrl", params)
        if not isinstance(sources, list):
            raise RuntimeError("平台原声列表格式无效。")
        return capture_audio(sources, params["startTimeStamp"], params["endTimeStamp"],
                             "https://" + urlsplit(LIST_URL).netloc + "/", destination, self.cancelled)

    def read_platform_transcript(self, service, window, hits, cancelled, progress=lambda _: None):
        self.query_history = []
        collected = []
        window_offset = (clock_seconds(window.start)-clock_seconds(service.start)) % 86400
        if window_offset:
            preceding = Service(window.number, service.start, window.start)
            collected.extend(self.read_platform_slice(preceding, cancelled, query_end=service.end))
        for offset in range(0, window.seconds, 120):
            if cancelled():
                raise BatchCancelled
            begin = clock_seconds(window.start) + offset
            seconds = min(120, window.seconds - offset)
            part = Service(window.number, clock_text(begin), clock_text(begin + seconds))
            progress(f"正在读取平台文字 {part.start}–{part.end}，已取得 {len(collected)} 条")
            collected.extend(self.read_platform_slice(part, cancelled, query_end=service.end))
        unique = {}
        for row in collected:
            identity = ('id', row['platform_id']) if row.get('platform_id') is not None else (
                'content', row['platform_time'], row['speaker'], row['text'])
            if identity in unique and unique[identity] != row:
                raise RuntimeError('平台同一发言记录内容发生变化，请重试，避免使用不一致原文。')
            unique[identity] = row
        collected = list(unique.values())
        def relative(row):
            return (clock_seconds(row["platform_time"])-clock_seconds(service.start)) % 86400 - window_offset
        rows = sorted((row for row in collected if relative(row) < window.seconds
                       and (relative(row) >= 0 or relative(row) + row["duration"] > 0)), key=relative)
        if not rows:
            raise RuntimeError("设定范围内没有取得平台转录文字。")
        if any(not any(row["platform_time"] == hit for row in rows) for hit in hits):
            raise RuntimeError(f"提取的文字缺少推诿触发行，已停止本段分析（已读 {len(rows)} 条，"
                               f"{rows[0]['platform_time']}–{rows[-1]['platform_time']}）。")
        for index, row in enumerate(rows, 1):
            offset = relative(row)
            row.update(id=index, start=offset, end=offset + row["duration"])
        triggers = []
        for index, hit in enumerate(sorted(hits), 1):
            source = self.trigger_details.get(hit, {"time": hit, "keywords": [], "source_text": ""})
            triggers.append({**source, "id": f"trigger-{index}",
                             "segment_ids": [row["id"] for row in rows if row["platform_time"] == hit]})
        return {"source": "quality_platform", "window": asdict(window),
                "service": asdict(service), "segments": rows, "triggers": triggers}

    def read_platform_slice(self, window, cancelled, *, query_end=None):
        if clock_seconds(window.start) > clock_seconds(window.end):
            if window.end != "00:00:00":
                return (self.read_platform_slice(Service(window.number, window.start, "00:00:00"), cancelled)
                        + self.read_platform_slice(Service(window.number, "00:00:00", window.end), cancelled))
            query = Service(window.number, window.start, "23:59:59")
        else:
            query = window
        if query_end is not None:
            # The platform requires the WHOLE utterance to fit inside a query.
            # Extend all internal query ends to this customer's natural end;
            # retain only starts owned by this slice below. This also protects
            # recursive subdivisions and arbitrarily long boundary utterances.
            query = Service(window.number, window.start, query_end)
        data = self.query_dialogue(query)
        raw = data.get("recordDetailList")
        def matches_range(records):
            return isinstance(records, list) and all(
                query.contains(platform_clock(row)) or platform_clock(row) == query.end
                for row in records
            )
        if not matches_range(raw):
            if cancelled():
                raise BatchCancelled
            self.page.wait_for_timeout(500)
            data = self.query_dialogue(query)
            raw = data.get("recordDetailList")
        if not matches_range(raw):
            raise RuntimeError(f"平台返回的发言时间与请求范围 {window.start}–{window.end} 不一致，"
                               "已停止本段分析，避免使用旧数据。")
        total = data.get("total")
        if not isinstance(raw, list) or not isinstance(total, int) or total < len(raw):
            raise RuntimeError("平台返回的文字记录或总条数无效，已停止分析。")
        stamps = [clock_seconds(platform_clock(row)) for row in raw]
        if query_end is not None and stamps != sorted(stamps):
            raise RuntimeError('平台发言未按时间排序，无法确认分页完整性，已停止分析。')
        # An ascending returned prefix that reaches the next slice proves this
        # slice is complete, even when later dialogue exceeds the API page cap.
        reaches_end = bool(query_end and raw and clock_seconds(window.start) < clock_seconds(window.end)
                           and stamps[-1] >= clock_seconds(window.end))
        if (len(raw) >= 50 or total > len(raw)) and not reaches_end:
            if window.seconds <= 1 and total > len(raw):
                raise RuntimeError("同一秒的对话超过平台单批上限，无法确认全部文字，已停止分析。")
            if window.seconds > 1:
                split = clock_text(clock_seconds(window.start) + window.seconds // 2)
                return (self.read_platform_slice(Service(window.number, window.start, split), cancelled, query_end=query_end)
                        + self.read_platform_slice(Service(window.number, split, window.end), cancelled, query_end=query_end))
        if cancelled():
            raise BatchCancelled
        rows = []
        for source in raw:
            stamp = platform_clock(source)
            if not window.contains(stamp):
                continue
            content = source.get("content")
            if not isinstance(content, str):
                raise RuntimeError("平台发言缺少原文，已停止分析。")
            if not content.strip():
                continue
            staff = source.get("isStaff") in (True, 1, "1", "true")
            name = source.get("personName")
            speaker = "营业员" if staff else "客户"
            if isinstance(name, str) and name.strip() and name.strip() != speaker:
                speaker += "（" + name.strip() + "）"
            duration = source.get("duration", 0)
            try:
                # The platform's timeFil renderer divides duration by 1000.
                duration = max(0, float(duration)) / 1000
            except (TypeError, ValueError):
                duration = 0
            if not math.isfinite(duration):
                duration = 0
            rows.append({
                "platform_id": source.get("id"), "platform_time": stamp,
                "text": content, "speaker": speaker,
                "platform_speaker": source.get("speaker"), "duration": duration,
            })
        return rows





    def back_to_list(self):
        self.open_list()
        self.same_site()
        self.page.wait_for_url(LIST_ROUTE)

    def next_page(self, number, previous):
        if not previous:
            raise RuntimeError('当前列表为空，不能继续翻页；请重新查询。')
        next_link = self.page.get_by_role("listitem").filter(has_text=re.compile(rf"^{number}$")).filter(visible=True)
        if not next_link.count():
            next_link = self.page.locator('.el-pagination:visible .btn-next')
            if not next_link.count():next_link=self.page.get_by_role("button", name="", exact=True).filter(visible=True)
            if not next_link.count() or not next_link.last.is_enabled():
                return False
        self.change_page(number,previous,next_link.last)
        return True

    def change_page(self,number,previous,control=None):
        if self.cancelled():raise BatchCancelled
        jumper=None
        if control is None:
            choices=self.page.get_by_role('listitem').filter(has_text=re.compile(rf'^{number}$')).filter(visible=True)
            if not choices.count():
                jumper=self.page.locator('.el-pagination:visible .el-pagination__jump input')
                if not jumper.count():raise RuntimeError(f'找不到第 {number} 页入口，已保留已完成材料。')
            else:control=choices.last
        with self.page.expect_response(lambda response: urlsplit(response.url).path.endswith('/reqvoice/checkRecordList')
                and response.request.method.upper()=='POST',timeout=45000) as pending:
            if jumper is not None:
                jumper.last.fill(str(number));jumper.last.press('Enter')
            else:control.click()
        response=pending.value;response.finished()
        payload=response.json()
        if response.status!=200 or not isinstance(payload,dict) or payload.get('code')!=200:
            raise RuntimeError(f'第 {number} 页查询失败，请检查平台状态。')
        self.page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
        for _ in range(8):
            if self.cancelled():raise BatchCancelled
            current=self.list_rows()
            if current and current!=previous:return current
            self.page.wait_for_timeout(250)
        raise RuntimeError(f'第 {number} 页未返回新的完整列表，已停止以避免重复或跳过记录。')

    def set_query(self,values):
        from platform_filters import read_filters,prepare_filters,apply_filters
        self.wait_visible(self.page.get_by_role('button',name='搜索',exact=True),'等待质检列表搜索按钮')
        current=read_filters(self.page)['values']
        if any(current.get(key)!=value for key,value in values.items() if key!='keyword'):
            prepare_filters(self.page,values)
        else:apply_filters(self.page,{'keyword':values.get('keyword','')})

    def open_queued_record(self,record):
        if self.cancelled():raise BatchCancelled
        if not LIST_ROUTE.search(self.page.url):self.back_to_list()
        if record in self.list_rows():
            self.open_record(record);return
        from platform_filters import read_filters
        self.wait_visible(self.page.get_by_role('button',name='搜索',exact=True),'等待质检列表搜索按钮')
        base=self.query_filters if self.query_filters is not None else read_filters(self.page)['values']
        lookup={**base,'keyword':record}
        self.set_query(lookup)
        for attempt in range(2):
            if self.cancelled():raise BatchCancelled
            self.submit_list_query()
            current=self.list_rows()
            if hasattr(self,'result_root'):
                write_json(self.result_root/record/'编号定位.json',{'record':record,'attempt':attempt+1,
                           'returned_records':current,'query':lookup,'found':record in current})
            if record in current:
                self.open_record(record);return
            self.page.wait_for_timeout(300)
        raise RuntimeError(f'按唯一编号 {record} 查询两次仍未找到；可能已被移除或权限变化，已记录该项并继续其他编号。')

    def collect_records(self,limit=None,progress=lambda _:None,publish=lambda _:None):
        records=[];seen=set();number=1
        while not self.cancelled():
            current=self.list_rows()
            if not current:return records
            new=[record for record in current if record not in seen]
            if not new:raise RuntimeError('列表翻页后没有新的质检编号，已保存待办队列，请检查平台分页。')
            for record in new:
                seen.add(record);records.append(record)
                if limit and len(records)>=limit:
                    publish(records.copy());return records
            publish(records.copy());progress(f'已收集 {len(records)} 个质检编号，正在检查下一页…')
            number+=1
            if not self.next_page(number,current):return records
        raise BatchCancelled




def analysis_groups(rows, limit=6500):
    group, size = [], 0
    for row in rows:
        estimate = len(json.dumps(row["text"], ensure_ascii=False)) + 40
        if group and size + estimate > limit:
            yield group
            group, size = [], 0
        group.append(row)
        size += estimate
    if group:
        yield group


def trigger_context(rows, trigger, limit=5500):
    indices = [index for index, row in enumerate(rows) if row["id"] in trigger["segment_ids"]]
    if not indices:
        raise RuntimeError("触发词分析缺少对应的原文行。")
    left, right = min(indices), max(indices) + 1
    size = sum(len(json.dumps(row["text"], ensure_ascii=False)) + 80 for row in rows[left:right])
    if size > limit:
        raise RuntimeError("触发行过长，无法在模型窗口内可靠分析。")
    while left > 0 or right < len(rows):
        changed = False
        if left > 0:
            cost = len(json.dumps(rows[left - 1]["text"], ensure_ascii=False)) + 80
            if size + cost <= limit:
                left -= 1
                size += cost
                changed = True
        if right < len(rows):
            cost = len(json.dumps(rows[right]["text"], ensure_ascii=False)) + 80
            if size + cost <= limit:
                right += 1
                size += cost
                changed = True
        if not changed:
            break
    return rows[left:right]


def screening_decision(results):
    """Prioritize suspects; a non-suspect result needs all assessed units covered."""
    decisions=[result.get('decision','无法判定') for result in results]
    if any('疑似推诿' in decision for decision in decisions):return '疑似推诿'
    if decisions and all(decision in ('倾向非推诿','未发现推诿') for decision in decisions):return '倾向非推诿'
    return '无法判定'


def process_platform_text(transcript, status, business_rules):
    rows, windows = transcript["segments"], []
    triggers = transcript.get("triggers", [])
    write_json(status.parent / "平台转录.json", transcript)
    from analysis_backend import load_settings
    context_limit=100000
    groups = list(analysis_groups(rows,context_limit))
    embedded = len(groups) == 1 and len(triggers) <= 3
    for group in groups:
        windows.append({"start": group[0]["start"], "end": group[-1]["end"],
                        **analyze({"segments": group, "triggers": triggers if embedded else [],'autonomous':True},
                                  business_rules=business_rules)})
        if not windows[-1].get("summary", "").strip():
            raise RuntimeError("大模型未生成完整的对话总结，请重试本段分析。")
    decision = screening_decision(windows)
    limitations = []
    if not business_rules:
        limitations.append("未设置已有规则，本次由模型自主初筛，需人工核实")
    if not windows:
        limitations.append("没有可用平台文字")
    if len(windows) > 1:
        limitations.append("服务分多个分析窗口，人工应结合全段复核")
        if any(window["decision"] == "疑似推诿" for window in windows):
            decision = "疑似推诿，待核对完整服务"
    summary = windows[0].get("summary", "") if len(windows) == 1 else ""
    if len(windows) > 1:
        overview = [{"id": index, "speaker": "分段总结", "text": window.get("summary", ""),
                     "start": window["start"], "end": window["end"]}
                    for index, window in enumerate(windows, 1)]
        summary = analyze({"segments": overview})["summary"]
        if not summary.strip():
            raise RuntimeError("大模型未生成完整的整体总结，请重试本段分析。")
    interpretations = [item for window in windows for item in window.get("trigger_analysis", [])]
    trigger_results=[]
    if not embedded:
        for trigger in triggers:
            context = trigger_context(rows, trigger,context_limit)
            result = analyze({"segments": context, "triggers": [trigger],'autonomous':True},
                             business_rules=business_rules)
            interpretations.extend(result["trigger_analysis"])
            trigger_results.append(result)
        if trigger_results:
            decision=screening_decision(trigger_results)
    if triggers and len(interpretations) != len(triggers):
        raise RuntimeError("触发词指代分析未完成，已停止生成成功报告。")
    if any(item["clarity"] != "明确" for item in interpretations):
        limitations.append("部分细节仍需人工核对；初筛已结合上下文和规则给出倾向")
    write_json(status.parent / "分析报告.json", {
        "decision": decision, "review_required": True,
        "source": "quality_platform",
        "rules_snapshot": business_rules,
        "summary": summary,
        "trigger_analysis": interpretations,
        "limitations": limitations, "analysis_windows": windows,
        "trigger_assessments":trigger_results,
        "rule_reason":"\n\n".join(result['rule_reason'] for result in (trigger_results or windows) if result.get('rule_reason')),
        'judgment_basis':'、'.join(dict.fromkeys(result.get('judgment_basis','待确认') for result in (trigger_results or windows))),
    })


def read_rules(path):
    if path is None:
        return None
    rules = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rules, dict) or not rules or any(
        not key.strip() or not isinstance(value, str) or not value.strip()
        for key, value in rules.items()
    ):
        raise ValueError("规则文件应为 JSON 对象，键为正式规则编号，值为条款和适用条件。")
    if len(json.dumps(rules, ensure_ascii=False)) > 3500:
        raise ValueError("规则文件超过 3500 字符，请按本次质检的业务范围选择规则。")
    return rules


class BatchCancelled(Exception):
    pass




class ManagedInspectionBrowser:
    """Own one persistent browser context; never attach to a personal Chrome session."""
    def __init__(self, context):
        self.context = context
        self.closed = False
        context.on("close", lambda _: setattr(self, "closed", True))

    @property
    def contexts(self):
        return [] if self.closed else [self.context]

    def is_connected(self):
        return not self.closed and (self.context.browser is None or self.context.browser.is_connected())

    def close(self):
        if not self.closed:
            self.context.close()
            self.closed = True


def connect_inspection_browser(driver, progress, profile=None):
    profile = Path(profile) if profile else Path(os.environ["LOCALAPPDATA"]) / "service-audit-client" / "browser-profile"
    profile.mkdir(parents=True, exist_ok=True)
    progress("正在启动专用质检会话；本次运行期间将持续复用同一窗口。")
    context = driver.chromium.launch_persistent_context(
        user_data_dir=str(profile), channel="chrome", headless=False,
        chromium_sandbox=True, no_viewport=True, accept_downloads=False,
        args=["--start-maximized"],
        ignore_default_args=["--mute-audio"],
        timeout=45000,
    )
    browser = ManagedInspectionBrowser(context)
    try:
        page = next((page for page in context.pages
                     if urlsplit(page.url).netloc == urlsplit(LIST_URL).netloc), None)
        if page is None:
            page = context.pages[0] if context.pages else context.new_page()
            # Deep URLs are not served by the platform web server.
            page.goto("https://" + urlsplit(LIST_URL).netloc + "/", wait_until="domcontentloaded", timeout=45000)
        progress("专用会话已就绪，正在检查平台登录状态。")
        return browser
    except Exception:
        browser.close()
        raise


@contextmanager
def inspection_connection_lock():
    import msvcrt

    directory = STATE
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "chrome-connection.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise RuntimeError("已有一个稽核客户端正在采集。请使用那个客户端继续。") from error
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def existing_inspection_page(browser, previous=None, progress=lambda _: None):
    origin = urlsplit(LIST_URL)

    def matches(page):
        location = urlsplit(page.url)
        return not page.is_closed() and location.scheme == origin.scheme and location.netloc == origin.netloc

    if previous is not None and matches(previous):
        return previous
    pages = [page for context in browser.contexts for page in context.pages if matches(page)]
    if not pages:
        # Only repair a browser owned by this client. Never navigate an unrelated personal tab.
        context = getattr(browser, "context", None)
        if context is None or not browser.is_connected():
            raise RuntimeError("未找到质检会话，请重新启动客户端专用会话。")
        available = [page for page in context.pages if not page.is_closed()]
        if previous is not None and previous in available:
            page = previous
        elif available:
            page = available[0]
        else:
            page = context.new_page()
        progress("平台标签页已离开或关闭，正在原专用会话恢复平台入口。")
        # The platform does not serve SPA deep links directly; restore its root entry.
        page.goto("https://" + origin.netloc + "/", wait_until="domcontentloaded", timeout=45000)
        page.bring_to_front()
        if page.is_closed():
            raise RuntimeError("恢复平台页面时标签页被关闭，请保留专用会话窗口。")
        return page

    return next((page for page in pages if LIST_ROUTE.search(page.url)), pages[0])


def label_capture_page(page):
    # Keep a recognizable title on the dedicated client tab.
    origin = urlsplit(LIST_URL).netloc
    script = f"""() => {{
        if (location.host !== {json.dumps(origin)}) return;
        const title = {json.dumps(WINDOW_TITLE)};
        const label = () => {{
            if (window.serviceAuditTitleObserver || !document.head) return;
            if (document.title !== title) document.title = title;
            const observer = new MutationObserver(() => {{
                if (document.title !== title) document.title = title;
            }});
            observer.observe(document.head, {{childList: true, subtree: true, characterData: true}});
            window.serviceAuditTitleObserver = observer;
        }};
        if (document.readyState === 'loading') {{
            document.addEventListener('DOMContentLoaded', label, {{once: true}});
        }} else {{
            label();
        }}
    }}"""
    page.add_init_script(f"({script})()")
    page.evaluate(script)


@contextmanager
def inspection_page(existing=None):
    if existing is not None:
        yield existing
        return
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        browser = connect_inspection_browser(driver, print)
        try:
            page = existing_inspection_page(browser)
            Platform(page).open_list()
            yield page
        finally:
            browser.close()


@contextmanager
def batch_checkpoint(folder,plan,state):
    import traceback
    path=folder/'批次运行状态.json'
    write_json(path,state)
    try:
        yield
    except BatchCancelled:
        state.update(status='已停止');raise
    except Exception as error:
        state.update(status='中断',error=str(error),error_type=type(error).__name__,traceback=traceback.format_exc())
        raise
    else:state.update(status='完成')
    finally:
        state.update(updated=datetime.now().isoformat(timespec='seconds'),checked=len(plan),
                     analyzed=sum(row.get('status')=='已分析' for item in plan for row in item['services']))
        write_json(path,state)
        write_json(folder/'本次计划.json',plan)
        write_json(RESULTS/'本次计划.json',plan)


def run_batch(*, record=True, max_records=None, rules=None,
              wait_for_query=lambda: None, progress=print, publish=lambda *_: None, wait=time.sleep,
              cancelled=lambda: False, ensure_backend=lambda: None, page=None, submit_query=False,
              before_minutes=10, after_minutes=10, focus_rules=FOCUS_RULES, query_filters=None):
    before, after = round(before_minutes * 60), round(after_minutes * 60)
    if not all(math.isfinite(x) and x >= 0 for x in (before, after)) or before + after == 0:
        raise ValueError("触发前后须为非负时长，合计必须大于 0。")
    from result_store import new_batch
    folder = new_batch(query_filters or {},rules,root=RESULTS)
    plan = []
    state={'status':'运行中','stage':'连接平台','page':1,'record':None}
    with batch_checkpoint(folder,plan,state),inspection_page(page) as page:
        wait_for_query()
        if cancelled():
            raise BatchCancelled
        site = Platform(page)
        site.cancelled = cancelled
        site.result_root = folder
        site.focus_rules = tuple(focus_rules)
        import copy
        site.query_filters=copy.deepcopy(query_filters)
        site.same_site()
        if not LIST_ROUTE.search(page.url):
            raise RuntimeError("未进入质检结果列表，请检查专用 Chrome 当前页面。")
        if submit_query:
            state['stage']='提交查询'
            progress("正在提交质检列表查询…")
            site.submit_list_query()
        progress(f"结果目录 · {folder}")
        state['stage']='收集待办编号'
        write_json(folder/'批次运行状态.json',state)
        def queue_progress(ids):
            write_json(folder/'待办队列.json',[{'record':identity,'status':'待处理'} for identity in ids])
        queued=site.collect_records(max_records,progress,queue_progress)
        queue=[{'record':identity,'status':'待处理'} for identity in queued]
        write_json(folder/'待办队列.json',queue)
        state['queued']=len(queued)
        for index,record_id in enumerate(queued,1):
            if cancelled():raise BatchCancelled
            state['position']=index
            state.update(stage='处理质检详情',record=record_id)
            write_json(folder/'批次运行状态.json',state)
            progress(f"任务 {index}/{len(queued)} · 正在打开 {record_id} 的详情")
            item = {"record": record_id, "services": [], "unresolved": []}
            plan.append(item)
            try:
                site.open_queued_record(record_id)
                progress(f"{record_id} · 正在定位业务办理推诿命中")
                services, item["unresolved"] = site.inspect_hits()
                for pending in item["unresolved"]:
                    publish({
                        "record": record_id, "batch_id":folder.name,"issue": pending["hit_index"],
                        "hits": [pending["time"]] if pending.get("time") else [],
                        "status": "待核对", "error": pending["reason"],
                    })
                for service, hits in sorted(services.items(), key=lambda entry: entry[0].number):
                    for window, window_hits in recording_windows(service, hits, before, after):
                        result = {
                            **asdict(window), "seconds": window.seconds, "batch_id":folder.name,
                            "service_start": service.start, "service_end": service.end,
                            "before_minutes": before_minutes, "after_minutes": after_minutes,
                            "window_id": f"{record_id}-{window.number}-{window.start}-{window.end}",
                            "hits": sorted(window_hits), "record": record_id, "status": "已定位",
                        }
                        item["services"].append(result)
                        publish(result.copy())
                        if cancelled():
                            raise BatchCancelled
                        if record:
                            ensure_backend()
                            run_service(site, folder, record_id, service, result,
                                        rules, progress, cancelled)
                            publish(result.copy())
            except BatchCancelled:
                raise
            except Exception as error:
                item["error"] = str(error).splitlines()[0]
                import traceback
                write_json(folder/record_id/'错误诊断.json',{'record':record_id,'error':str(error),
                           'stage':state['stage'],'traceback':traceback.format_exc()})
                publish({
                    "record": record_id, "batch_id":folder.name,"issue": "record", "hits": [],
                    "status": "待核对", "error": item["error"],
                })
                progress(f"{record_id} · {item['error']}")
            finally:
                write_json(folder / "本次计划.json", plan)
                write_json(RESULTS / "本次计划.json", plan)
            queue[index-1].update(status='待核对' if item.get('error') or item['unresolved'] or any(row['status']=='失败' for row in item['services']) else '已完成',
                                  error=item.get('error'))
            write_json(folder/'待办队列.json',queue)
        if cancelled():raise BatchCancelled
        if queued and not any(item.get('error') or item['unresolved'] or any(row['status']=='失败' for row in item['services']) for item in plan):
            try:
                state['stage']='恢复原查询条件'
                if not LIST_ROUTE.search(page.url):site.back_to_list()
                if site.query_filters is not None:
                    site.set_query(site.query_filters);site.submit_list_query()
            except Exception as error:
                state['warning']='材料处理完成，恢复查询界面失败：'+str(error)
                progress(state['warning'])
        return plan





def run_service(site, folder, record, service, result, rules, progress, cancelled, reuse_materials=False):
    catalog=getattr(site,'service_catalog',{})
    fresh=catalog.get(service.number) if isinstance(catalog,dict) else None
    if fresh and fresh.start==service.start and (clock_seconds(fresh.end)-clock_seconds(service.end))%86400<=1:
        service=fresh
        result['service_end']=service.end
    window = Service(service.number, result["start"], result["end"])
    task = folder / record / f"平台文字-服务-{service.number:03}-{window.start.replace(':', '')}-{window.end.replace(':', '')}"
    task.mkdir(parents=True, exist_ok=True)
    status = task / "任务.json"
    report = task / "分析报告.json"
    result.update(report=str(report), source="quality_platform", rules=rules)
    try:
        progress(f"{record} · 正在提取平台文字（{window.start}–{window.end}）")
        transcript=None
        saved=task/"平台转录.json"
        if reuse_materials and saved.exists():
            candidate=json.loads(saved.read_text(encoding='utf-8'))
            if (candidate.get('service')==asdict(service) and candidate.get('window')==asdict(window)
                and {t['time'] for t in candidate.get('triggers',[])}==set(result['hits'])
                and all(t.get('platform_id')==site.trigger_details.get(t['time'],{}).get('platform_id') for t in candidate.get('triggers',[]))):
                transcript=candidate
        if transcript is None:transcript=site.read_platform_transcript(service, window, set(result["hits"]), cancelled, progress)
        result.update(status="已提取", utterances=len(transcript["segments"]))
        write_json(task / "平台转录.json", transcript)
        write_json(status, result)
        if cancelled():
            raise BatchCancelled
        progress(f"{record} · 正在截取平台原声（{window.start}–{window.end}）")
        window_offset = (clock_seconds(window.start)-clock_seconds(service.start)) % 86400
        first = max(-window_offset, min(row["start"] for row in transcript["segments"]))
        # Displayed speech timestamps lose milliseconds. Keep up to one second
        # of tail within this customer's boundary so the last word is intact.
        last = min(service.seconds-window_offset, max(row["end"] for row in transcript["segments"])+1)
        audio_window = Service(window.number, clock_text(clock_seconds(window.start)+int(first)),
                               clock_text(clock_seconds(window.start)+math.ceil(last)))
        previous=result.get('audio',{})
        expected=task/'复核录音.wav'
        reuse_audio=(reuse_materials and previous.get('path')==str(expected) and expected.is_file()
                     and previous.get('start')==audio_window.start and previous.get('end')==audio_window.end)
        if not reuse_audio:result["audio"] = site.capture_original_audio(audio_window, expected)
        audio = result["audio"]
        audio.update(start=audio_window.start, end=audio_window.end)
        audio_offset = (clock_seconds(audio_window.start)-clock_seconds(window.start)) % 86400
        if audio_offset > 43200:
            audio_offset -= 86400
        audio["offset_from_window"] = audio_offset
        audio["trigger_covered"] = all(any(
            part["source_start"] <= ((clock_seconds(hit)-clock_seconds(audio_window.start)) % 86400) < part["source_end"]
            for part in audio.get("timeline", [])) for hit in result["hits"])
        if not audio["trigger_covered"]:
            result["audio_warning"] = "已保留可播放录音，但触发位置的原声覆盖尚未确认，需人工核对。"
        write_json(status, result)
        progress(f"{record} · 正在总结对话并判断推诿")
        process_platform_text(transcript, status, rules)
        result.update(status="已分析", decision=json.loads(report.read_text(encoding="utf-8"))["decision"],
                      record_metadata=getattr(site,'record_identity',{}))
    except BatchCancelled:
        result["status"] = "已停止"
        write_json(status, result)
        raise
    except Exception as error:
        result.update(status="失败", error=str(error))
    result["queries"] = site.query_history
    write_json(status, result)
    if reuse_materials:sync_retried_task(folder,result)


def sync_retried_task(folder,result):
    """A successful material retry must also clear its stale batch failure."""
    folder=Path(folder)
    batch_plan=None
    for path in dict.fromkeys([folder/'本次计划.json',RESULTS/'本次计划.json']):
        if not path.exists():continue
        plan=json.loads(path.read_text(encoding='utf-8'));changed=False
        for item in plan:
            if item.get('record')!=result['record']:continue
            for row in item['services']:
                if row.get('report')==result.get('report'):
                    row.update(result)
                    if result['status']=='已分析':row.pop('error',None)
                    changed=True
        if changed:
            write_json(path,plan)
            if path==folder/'本次计划.json':batch_plan=plan
    if batch_plan is None:return
    queue_file=folder/'待办队列.json'
    if queue_file.exists():
        queue=json.loads(queue_file.read_text(encoding='utf-8'))
        for entry in queue:
            if entry['record']!=result['record']:continue
            item=next((item for item in batch_plan if item['record']==entry['record']),None)
            if item:
                failed=item.get('error') or item['unresolved'] or any(row['status']!='已分析' for row in item['services'])
                entry.update(status='待核对' if failed else '已完成',error=item.get('error'))
        write_json(queue_file,queue)
    state_file=folder/'批次运行状态.json'
    if state_file.exists():
        state=json.loads(state_file.read_text(encoding='utf-8'))
        state.update(analyzed=sum(row['status']=='已分析' for item in batch_plan for row in item['services']),
                     failed=sum(bool(item.get('error'))+len(item['unresolved'])+sum(row['status']=='失败' for row in item['services']) for item in batch_plan),
                     updated=datetime.now().isoformat(timespec='seconds'))
        write_json(state_file,state)




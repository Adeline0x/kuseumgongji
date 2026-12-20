"""KUSEUM 개인비교과 신청 '모집중' 목록을 확인해서, 새 프로그램이 뜨면 ntfy로 폰 알림을 보냅니다.

환경변수
  KUSEUM_COOKIE     로그인한 브라우저의 Cookie 헤더 값 (필수)
  NTFY_TOPIC        ntfy 토픽 이름 (필수)
  FILTER_KEYWORDS   (선택) 쉼표로 구분한 키워드. 부서/제목/신청학과에 하나라도 들어 있는 프로그램만 알림
  STATE_FILE        (선택) 기본값 seen.json
  HTML_FILE         (테스트용) 지정하면 사이트 대신 이 파일을 읽고, 알림은 보내지 않고 출력만 함
"""
import json
import os
import re
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup

LIST_URL = (
    "https://kuseum.korea.ac.kr/ptfol/imng/icmpNsbjtPgm/"
    "5a2da4784090946376d0733cab816f04/findIcmpNsbjtPgmList.do"
)
# pgmAplySh=0001: 모집중 탭, sort=0001: 최신 등록순
PARAMS = {"paginationInfo.currentPageNo": 1, "sort": "0001", "pgmAplySh": "0001"}

STATE = Path(os.environ.get("STATE_FILE", "seen.json"))
HTML_FILE = os.environ.get("HTML_FILE")
TOPIC = os.environ.get("NTFY_TOPIC", "").strip().split("/")[-1]
COOKIE = re.sub(r"\s+", " ", os.environ.get("KUSEUM_COOKIE", "")).strip()
KEYWORDS = [k.strip() for k in os.environ.get("FILTER_KEYWORDS", "").split(",") if k.strip()]


def clean(text):
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def fetch_html():
    if HTML_FILE:
        return Path(HTML_FILE).read_text(encoding="utf-8")
    res = requests.get(
        LIST_URL,
        params=PARAMS,
        headers={"User-Agent": "Mozilla/5.0", "Cookie": COOKIE},
        timeout=30,
    )
    res.raise_for_status()
    return res.text


def parse(html):
    """(로그인 여부, {프로그램ID: 정보}) 반환"""
    soup = BeautifulSoup(html, "html.parser")
    if not soup.select_one("form#sppiinpSearch"):
        return False, {}

    items = {}
    for tr in soup.select("table.t_img tbody tr"):
        link = tr.select_one("p.text02 a.detailBtn")
        if not link:
            continue
        try:
            pid = json.loads(link.get("data-params", "{}")).get("encSddpbSeq")
        except json.JSONDecodeError:
            pid = None
        if not pid:
            continue

        info = {"title": clean(link.get_text()), "dept": "", "period": "", "capacity": "", "target": ""}
        dept = tr.select_one("ul.text01 span.sub_text_")
        info["dept"] = clean(dept.get_text()) if dept else ""
        for dl in tr.select("ul.text04 dl"):
            key = clean(dl.dt.get_text()) if dl.dt else ""
            val = clean(dl.dd.get_text()) if dl.dd else ""
            if key == "신청기간":
                info["period"] = val
            elif key == "신청학과":
                info["target"] = val
        for li in tr.select("div.t_btn_box ul li"):
            t = clean(li.get_text())
            if t.startswith("모집정원"):
                info["capacity"] = t
        items[pid] = info
    return True, items


def matches_filter(info):
    if not KEYWORDS:
        return True
    haystack = " ".join([info["dept"], info["title"], info["target"]])
    return any(k in haystack for k in KEYWORDS)


def push(title, message, click=None, priority=4):
    payload = {"topic": TOPIC, "title": title, "message": message, "priority": priority}
    if click:
        payload["click"] = click
    res = requests.post("https://ntfy.sh", json=payload, timeout=20)
    if not res.ok:
        print("ntfy 오류:", res.status_code, res.text, "| 토픽 글자수:", len(TOPIC))
        res.raise_for_status()


def main():
    logged_in, items = parse(fetch_html())
    state = json.loads(STATE.read_text()) if STATE.exists() else None
    first_run = state is None
    seen = set(state["seen"]) if state else set()
    expired_notified = state.get("expired_notified", False) if state else False
    dry = bool(HTML_FILE)

    if not logged_in:
        print("로그인이 풀린 것 같아요.")
        if not dry and not expired_notified:
            push("KUSEUM 로그인 만료", "로그인이 풀렸어요. 쿠키를 새로 복사해서 GitHub Secrets의 KUSEUM_COOKIE를 갱신해 주세요.", priority=5)
            expired_notified = True
        if not dry:
            STATE.write_text(json.dumps({"seen": sorted(seen), "expired_notified": expired_notified}, ensure_ascii=False))
        sys.exit(0)

    print(f"모집중 프로그램 {len(items)}개 확인")
    for pid, info in items.items():
        print(f" - [{info['dept']}] {info['title']} | {info['period']} | {info['capacity']}")

    if not first_run or dry:
        for pid, info in items.items():
            if pid in seen and not dry:
                continue
            if not matches_filter(info):
                continue
            if dry:
                continue
            body = f"{info['title']}\n{info['dept']}\n신청기간 {info['period']}\n{info['capacity']}"
            push("새 개인비교과 모집", body, click=LIST_URL + "?pgmAplySh=0001&sort=0001")
            print("알림 전송:", info["title"])
    else:
        print("첫 실행: 현재 목록을 기준으로 저장만 하고 알림은 보내지 않습니다.")

    if not dry:
        STATE.write_text(
            json.dumps({"seen": sorted(seen | set(items)), "expired_notified": False}, ensure_ascii=False)
        )


if __name__ == "__main__":
    main()

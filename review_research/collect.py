"""분야별 Play 스토어 앱 검색 + 1~2점 리뷰 수집.

사용 예:
    python review_research/collect.py --field 1
    python review_research/collect.py --field 1 --apps-per-keyword 10 --reviews-per-score 300 --since 2024-01-01

결과:
    data/<slug>/apps.csv     앱 목록 (설치 수, 평점, 개발사 등)
    data/<slug>/reviews.csv  1~2점 리뷰 (작성자 이름은 저장하지 않음)
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

from google_play_scraper import Sort, app as app_detail, reviews, search

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fields import get_field  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LANG, COUNTRY = "ko", "kr"

APP_COLUMNS = ["appId", "title", "developer", "genre", "score", "ratings", "reviews",
               "realInstalls", "installs", "free", "containsAds", "offersIAP", "updated",
               "keywords", "url"]
REVIEW_COLUMNS = ["reviewId", "appId", "appTitle", "score", "content", "thumbsUpCount",
                  "appVersion", "at", "hasReply"]


def retry(fn, *args, tries: int = 3, **kwargs):
    for i in range(tries):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # 스크래퍼는 네트워크/파싱 오류를 다양한 형태로 던진다
            if i == tries - 1:
                print(f"  ! 실패: {fn.__name__}{args[:1]} - {e}", file=sys.stderr)
                return None
            time.sleep(2 * (i + 1))


def find_apps(field: dict, per_keyword: int) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for kw in field["keywords"]:
        hits = retry(search, kw, lang=LANG, country=COUNTRY, n_hits=per_keyword) or []
        print(f"- '{kw}': {len(hits)}개")
        for h in hits:
            app_id = h.get("appId")
            if not app_id:
                continue
            found.setdefault(app_id, {"keywords": []})["keywords"].append(kw)
        time.sleep(0.5)
    for app_id in field.get("include_apps", []):
        found.setdefault(app_id, {"keywords": []})["keywords"].append("(수동 포함)")
    return found


def fetch_details(found: dict[str, dict]) -> list[dict]:
    rows = []
    for app_id, meta in found.items():
        d = retry(app_detail, app_id, lang=LANG, country=COUNTRY)
        if not d:
            continue
        updated = d.get("updated")
        rows.append({
            **{k: d.get(k) for k in APP_COLUMNS if k in d},
            "updated": datetime.fromtimestamp(updated).date().isoformat() if updated else "",
            "keywords": ", ".join(meta["keywords"]),
            "url": f"https://play.google.com/store/apps/details?id={app_id}",
        })
        time.sleep(0.3)
    rows.sort(key=lambda r: r.get("realInstalls") or 0, reverse=True)
    return rows


def fetch_low_reviews(app_row: dict, per_score: int, since: datetime | None) -> list[dict]:
    out = []
    for score in (1, 2):
        result = retry(reviews, app_row["appId"], lang=LANG, country=COUNTRY,
                       sort=Sort.NEWEST, count=per_score, filter_score_with=score)
        items = result[0] if result else []
        for r in items:
            at = r.get("at")
            if since and at and at < since:
                continue
            text = (r.get("content") or "").strip()
            if len(text) < 5:  # "별로", "ㅡㅡ" 같은 내용 없는 리뷰 제외
                continue
            out.append({
                "reviewId": r.get("reviewId"),
                "appId": app_row["appId"],
                "appTitle": app_row.get("title"),
                "score": r.get("score"),
                "content": text.replace("\r", " ").replace("\n", " "),
                "thumbsUpCount": r.get("thumbsUpCount") or 0,
                "appVersion": r.get("appVersion") or "",
                "at": at.date().isoformat() if at else "",
                "hasReply": bool(r.get("replyContent")),
            })
        time.sleep(0.5)
    return out


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as f:  # 엑셀에서 한글이 깨지지 않도록 BOM
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--field", required=True, help="분야 번호(1~12) 또는 slug")
    p.add_argument("--apps-per-keyword", type=int, default=8, help="키워드당 검색 결과 앱 수")
    p.add_argument("--reviews-per-score", type=int, default=200, help="앱당 1점/2점 각각 수집할 최신 리뷰 수")
    p.add_argument("--since", default="2024-01-01", help="이 날짜 이후 리뷰만 (YYYY-MM-DD, 빈 값이면 전체)")
    p.add_argument("--min-installs", type=int, default=1000, help="설치 수가 이보다 적은 앱은 제외")
    args = p.parse_args()

    field = get_field(args.field)
    since = datetime.fromisoformat(args.since) if args.since else None
    out_dir = ROOT / "data" / field["slug"]
    print(f"[{field['name']}] 앱 검색 중...")

    found = find_apps(field, args.apps_per_keyword)
    print(f"고유 앱 {len(found)}개, 상세 정보 수집 중...")
    apps = [a for a in fetch_details(found) if (a.get("realInstalls") or 0) >= args.min_installs]
    write_csv(out_dir / "apps.csv", apps, APP_COLUMNS)
    print(f"설치 {args.min_installs:,}회 이상 앱 {len(apps)}개 -> {out_dir / 'apps.csv'}")

    all_reviews = []
    for i, a in enumerate(apps, 1):
        rs = fetch_low_reviews(a, args.reviews_per_score, since)
        print(f"  [{i}/{len(apps)}] {a.get('title')}: 1~2점 리뷰 {len(rs)}개")
        all_reviews.extend(rs)
    write_csv(out_dir / "reviews.csv", all_reviews, REVIEW_COLUMNS)
    print(f"리뷰 {len(all_reviews)}개 -> {out_dir / 'reviews.csv'}")


if __name__ == "__main__":
    main()

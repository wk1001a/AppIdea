"""수집한 1~2점 리뷰를 Claude로 불만 유형 분류·집계하고 리포트를 만든다.

사용 예:
    python review_research/analyze.py --field 1
    python review_research/analyze.py --field 1 --retaxonomy      # 불만 유형 목록을 새로 만들기
    python review_research/analyze.py --field 1 --no-insight      # 마지막 해석 단계 생략

단계:
    1) 리뷰 표본으로 이 분야의 불만 유형 목록(taxonomy) 생성  -> taxonomy.json (재사용)
    2) 전체 리뷰를 배치로 유형 분류 (다중 라벨)               -> classified.jsonl (중단 후 이어하기 가능)
    3) 유형별 리뷰 수·앱 수 집계 + 예시 리뷰                   -> summary.csv, report.md
    4) (선택) 집계 결과를 보고 1인 개발 틈새 해석               -> report.md 하단

인증: ANTHROPIC_API_KEY 환경 변수 또는 `ant auth login` 프로필.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

import anthropic

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fields import get_field  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MODEL = "claude-opus-5-5"
BATCH_SIZE = 40
MAX_REVIEW_CHARS = 600  # 아주 긴 리뷰는 분류에 필요한 앞부분만 사용

client = anthropic.Anthropic()


# ---------------------------------------------------------------- Claude 호출

def ask_json(prompt: str, schema: dict, effort: str, max_tokens: int = 16000) -> dict:
    """구조화 출력(JSON 스키마)으로 Claude를 호출하고 dict를 돌려준다.

    거절(refusal) 시 서버 측 기본 대체 모델로 자동 재시도하도록 fallbacks를 켠다.
    """
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={
            "effort": effort,
            "format": {"type": "json_schema", "schema": schema},
        },
        messages=[{"role": "user", "content": prompt}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError(f"모델이 요청을 거절함: {response.stop_details}")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("출력이 max_tokens에서 잘림 - BATCH_SIZE를 줄여 다시 실행하세요")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)


# ---------------------------------------------------------------- 데이터 입출력

def load_reviews(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["thumbsUpCount"] = int(r.get("thumbsUpCount") or 0)
    return rows


def load_apps(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def load_classified(path: Path) -> dict[str, list[str]]:
    done: dict[str, list[str]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done[rec["reviewId"]] = rec["categories"]
    return done


# ---------------------------------------------------------------- 1) 불만 유형 목록

TAXONOMY_SCHEMA = {
    "type": "object",
    "properties": {
        "categories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "영문 snake_case 짧은 식별자"},
                    "name": {"type": "string", "description": "한국어 이름 (15자 이내)"},
                    "description": {"type": "string", "description": "분류 기준 한두 문장"},
                },
                "required": ["id", "name", "description"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["categories"],
    "additionalProperties": False,
}


def sample_for_taxonomy(rows: list[dict], n: int = 300) -> list[dict]:
    """앱별로 고르게 섞어 표본 추출 (리뷰 많은 앱 하나가 목록을 좌우하지 않게)."""
    by_app = defaultdict(list)
    for r in rows:
        by_app[r["appId"]].append(r)
    rng = random.Random(42)
    for lst in by_app.values():
        rng.shuffle(lst)
    sample, i = [], 0
    while len(sample) < n and any(i < len(lst) for lst in by_app.values()):
        for lst in by_app.values():
            if i < len(lst) and len(sample) < n:
                sample.append(lst[i])
        i += 1
    return sample


def build_taxonomy(field: dict, rows: list[dict]) -> list[dict]:
    sample = sample_for_taxonomy(rows)
    lines = "\n".join(f"- [{r['appTitle']}] {r['content'][:MAX_REVIEW_CHARS]}" for r in sample)
    prompt = f"""아래는 Play 스토어 '{field['name']}' 분야 앱들의 1~2점 리뷰 표본입니다.

이 리뷰들을 분류할 **불만 유형 목록**을 10~16개 만들어 주세요.

기준:
- 앱 하나에만 해당하는 유형이 아니라 여러 앱에 걸쳐 반복될 수 있는 수준으로 묶을 것
- 제품 개선으로 해결 가능한 형태로 구체적으로 쓸 것
  (예: "광고 과다", "유료 구매 후 구독 재요구", "동기화/백업 데이터 유실", "위젯 미지원·오작동")
- "버그" 같이 너무 넓은 유형은 무엇이 고장나는지에 따라 나눌 것
- 마지막에 반드시 `other`(기타 불만)와 `not_complaint`(불만 아님/내용 없음) 두 개를 포함할 것

리뷰 표본 ({len(sample)}개):
{lines}
"""
    result = ask_json(prompt, TAXONOMY_SCHEMA, effort="high")
    cats = result["categories"]
    ids = {c["id"] for c in cats}
    for must, name in (("other", "기타 불만"), ("not_complaint", "불만 아님")):
        if must not in ids:
            cats.append({"id": must, "name": name, "description": name})
    return cats


# ---------------------------------------------------------------- 2) 분류

def classify_batch(field: dict, taxonomy: list[dict], batch: list[dict]) -> list[dict]:
    cat_ids = [c["id"] for c in taxonomy]
    schema = {
        "type": "object",
        "properties": {
            "results": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "i": {"type": "integer"},
                        "categories": {"type": "array", "items": {"type": "string", "enum": cat_ids}},
                    },
                    "required": ["i", "categories"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["results"],
        "additionalProperties": False,
    }
    cat_text = "\n".join(f"- {c['id']}: {c['name']} — {c['description']}" for c in taxonomy)
    review_text = "\n".join(
        f"{i}. [{r['appTitle']}] {r['content'][:MAX_REVIEW_CHARS]}" for i, r in enumerate(batch)
    )
    prompt = f"""'{field['name']}' 분야 앱의 1~2점 리뷰를 불만 유형으로 분류하세요.

불만 유형:
{cat_text}

규칙:
- 리뷰마다 해당하는 유형을 모두 고르되(최대 3개), 주된 불만을 먼저 쓸 것
- 어느 유형에도 맞지 않는 불만은 other, 불만 내용이 없으면 not_complaint
- 모든 리뷰 번호(i)에 대해 결과를 하나씩 낼 것

리뷰:
{review_text}
"""
    result = ask_json(prompt, schema, effort="low")
    by_i = {r["i"]: r["categories"] for r in result["results"]}
    return [
        {"reviewId": r["reviewId"], "categories": by_i.get(i) or ["other"]}
        for i, r in enumerate(batch)
    ]


def classify_all(field: dict, taxonomy: list[dict], rows: list[dict], out_path: Path, workers: int) -> dict:
    done = load_classified(out_path)
    todo = [r for r in rows if r["reviewId"] not in done]
    batches = [todo[i:i + BATCH_SIZE] for i in range(0, len(todo), BATCH_SIZE)]
    print(f"분류: 전체 {len(rows)}개 중 완료 {len(done)}개, 남은 배치 {len(batches)}개")
    if not batches:
        return done
    with out_path.open("a", encoding="utf-8") as f, ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(classify_batch, field, taxonomy, b): n for n, b in enumerate(batches, 1)}
        for fut in as_completed(futures):
            n = futures[fut]
            try:
                recs = fut.result()
            except Exception as e:
                print(f"  ! 배치 {n} 실패 (다시 실행하면 이어서 처리): {e}", file=sys.stderr)
                continue
            for rec in recs:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done[rec["reviewId"]] = rec["categories"]
            f.flush()
            print(f"  배치 {n}/{len(batches)} 완료")
    return done


# ---------------------------------------------------------------- 3) 집계·리포트

def aggregate(taxonomy: list[dict], rows: list[dict], labels: dict[str, list[str]]) -> list[dict]:
    names = {c["id"]: c for c in taxonomy}
    stats = {cid: {"reviews": [], "apps": Counter()} for cid in names}
    complaint_total = 0
    for r in rows:
        cats = labels.get(r["reviewId"])
        if not cats:
            continue
        if cats != ["not_complaint"]:
            complaint_total += 1
        for cid in dict.fromkeys(cats):  # 중복 제거, 순서 유지
            if cid in stats:
                stats[cid]["reviews"].append(r)
                stats[cid]["apps"][r["appTitle"]] += 1
    summary = []
    for cid, s in stats.items():
        if cid == "not_complaint" or not s["reviews"]:
            continue
        examples = sorted(s["reviews"], key=lambda r: (r["thumbsUpCount"], len(r["content"])), reverse=True)[:3]
        summary.append({
            "id": cid,
            "name": names[cid]["name"],
            "description": names[cid]["description"],
            "count": len(s["reviews"]),
            "share": len(s["reviews"]) / complaint_total if complaint_total else 0,
            "app_count": len(s["apps"]),
            "top_apps": s["apps"].most_common(5),
            "examples": examples,
        })
    summary.sort(key=lambda x: x["count"], reverse=True)
    return summary


def write_summary_csv(path: Path, summary: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["순위", "불만 유형", "설명", "리뷰 수", "불만 리뷰 중 비율", "해당 앱 수", "많이 나온 앱", "예시 리뷰"])
        for rank, s in enumerate(summary, 1):
            w.writerow([
                rank, s["name"], s["description"], s["count"], f"{s['share']:.1%}", s["app_count"],
                "; ".join(f"{a}({n})" for a, n in s["top_apps"]),
                s["examples"][0]["content"][:200] if s["examples"] else "",
            ])


def app_table(apps: list[dict], rows: list[dict]) -> str:
    low = Counter(r["appId"] for r in rows)
    lines = ["| 앱 | 개발사 | 설치 | 평점 | 수집한 1~2점 리뷰 | 광고 | 인앱결제 |", "|---|---|---:|---:|---:|:-:|:-:|"]
    for a in apps:
        installs = int(float(a.get("realInstalls") or 0))
        score = float(a["score"]) if a.get("score") else 0
        lines.append(
            f"| {a.get('title')} | {a.get('developer')} | {installs:,} | {score:.2f} | {low.get(a['appId'], 0)} "
            f"| {'O' if a.get('containsAds') == 'True' else ''} | {'O' if a.get('offersIAP') == 'True' else ''} |"
        )
    return "\n".join(lines)


def render_report(field: dict, summary: list[dict], apps: list[dict], rows: list[dict],
                  labels: dict, top_n: int, insight: str | None) -> str:
    classified = sum(1 for r in rows if r["reviewId"] in labels)
    out = [
        f"# {field['name']} — 1~2점 리뷰 불만 분석",
        "",
        f"- 생성일: {date.today().isoformat()}",
        f"- 대상 앱: {len(apps)}개 / 1~2점 리뷰: {len(rows)}개 (분류 완료 {classified}개)",
        f"- 검색 키워드: {', '.join(field['keywords'])}",
        "- 비율은 '불만 아님'을 제외한 리뷰 기준이며, 리뷰 하나가 여러 유형에 걸칠 수 있어 합이 100%를 넘음",
        "",
        f"## 반복 불만 Top {top_n}",
        "",
        "| 순위 | 불만 유형 | 리뷰 수 | 비율 | 앱 수 | 많이 나온 앱 |",
        "|---:|---|---:|---:|---:|---|",
    ]
    for rank, s in enumerate(summary[:top_n], 1):
        apps_txt = ", ".join(f"{a}({n})" for a, n in s["top_apps"][:3])
        out.append(f"| {rank} | {s['name']} | {s['count']} | {s['share']:.1%} | {s['app_count']} | {apps_txt} |")
    out += ["", "## 유형별 상세", ""]
    for rank, s in enumerate(summary[:top_n], 1):
        out += [f"### {rank}. {s['name']} ({s['count']}건, 앱 {s['app_count']}개)", "", s["description"], ""]
        for ex in s["examples"]:
            text = ex["content"][:300].replace("|", "/")
            out.append(f"> **{ex['appTitle']}** ★{ex['score']} · 공감 {ex['thumbsUpCount']} · {ex['at']}  \n> {text}")
            out.append("")
    if insight:
        out += ["## 해석: 1인 개발 관점", "", insight, ""]
    out += ["## 대상 앱 목록", "", app_table(apps, rows), ""]
    return "\n".join(out)


# ---------------------------------------------------------------- 4) 해석

INSIGHT_SCHEMA = {
    "type": "object",
    "properties": {"markdown": {"type": "string"}},
    "required": ["markdown"],
    "additionalProperties": False,
}


def build_insight(field: dict, summary: list[dict], apps: list[dict], rows: list[dict], top_n: int) -> str:
    agg = "\n".join(
        f"{i}. {s['name']} — {s['count']}건({s['share']:.0%}), 앱 {s['app_count']}개, "
        f"주요 앱: {', '.join(a for a, _ in s['top_apps'][:3])}\n"
        + "\n".join(f"   예: {e['content'][:200]}" for e in s["examples"][:2])
        for i, s in enumerate(summary[:top_n], 1)
    )
    prompt = f"""1인 개발자(C#/.NET 10년, 장비·공장 SW 경력)가 Play 스토어 부업 앱 아이템을 찾고 있습니다.
'{field['name']}' 분야 앱들의 1~2점 리뷰를 분류·집계한 결과와 앱 목록을 보고 해석해 주세요.

개발자의 판단 기준:
- 수요가 있는 문제는 대부분 이미 누군가 풀고 있으므로 "욕먹는 앱을 더 잘 만들기"가 현실적
- 대형 플랫폼(토스, 네이버, 카카오, 삼성, 구글 등)이 무료로 장악한 영역은 피함
- 구독 또는 일회성 결제로 돈을 받을 명분이 있어야 함
- 서버는 필요하면 소형 VM 하나 정도까지 허용

다음을 한국어 마크다운으로 간결하게 (최대 600단어) 써 주세요. 데이터에 근거가 없는 추측은 추측이라고 표시:
1. 이 분야의 핵심 불만 3가지와 그것이 의미하는 사용자의 진짜 요구
2. 대형 플랫폼/무료 앱 장악 정도 (앱 목록의 개발사·설치 수 근거)
3. 1인 개발로 노려볼 만한 틈새 1~3개: 무엇을 더 잘 만들지, 돈 받을 명분, 예상 난이도
4. 이 분야를 계속 팔지 접을지 한 줄 결론

집계 결과:
{agg}

앱 목록:
{app_table(apps, rows)}
"""
    return ask_json(prompt, INSIGHT_SCHEMA, effort="high")["markdown"]


# ---------------------------------------------------------------- main

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--field", required=True, help="분야 번호(1~12) 또는 slug")
    p.add_argument("--top", type=int, default=10, help="리포트에 넣을 불만 유형 수")
    p.add_argument("--workers", type=int, default=4, help="동시 API 호출 수")
    p.add_argument("--limit", type=int, default=0, help="테스트용: 리뷰 N개만 분류 (0이면 전체)")
    p.add_argument("--retaxonomy", action="store_true", help="불만 유형 목록을 새로 생성 (기존 분류 결과도 초기화)")
    p.add_argument("--no-insight", action="store_true", help="마지막 해석 단계 생략")
    args = p.parse_args()

    field = get_field(args.field)
    d = ROOT / "data" / field["slug"]
    reviews_path = d / "reviews.csv"
    if not reviews_path.exists():
        sys.exit(f"{reviews_path} 가 없습니다. 먼저 collect.py --field {args.field} 를 실행하세요.")
    rows = load_reviews(reviews_path)
    if args.limit:
        rows = rows[:args.limit]
    apps = load_apps(d / "apps.csv")
    print(f"[{field['name']}] 리뷰 {len(rows)}개, 앱 {len(apps)}개")

    tax_path, cls_path = d / "taxonomy.json", d / "classified.jsonl"
    if args.retaxonomy or not tax_path.exists():
        print("불만 유형 목록 생성 중...")
        taxonomy = build_taxonomy(field, rows)
        tax_path.write_text(json.dumps(taxonomy, ensure_ascii=False, indent=2), encoding="utf-8")
        cls_path.unlink(missing_ok=True)  # 유형이 바뀌면 이전 분류는 무효
    else:
        taxonomy = json.loads(tax_path.read_text(encoding="utf-8"))
    print("유형: " + ", ".join(c["name"] for c in taxonomy))

    labels = classify_all(field, taxonomy, rows, cls_path, args.workers)
    summary = aggregate(taxonomy, rows, labels)
    write_summary_csv(d / "summary.csv", summary)

    insight = None
    if not args.no_insight and summary:
        print("해석 생성 중...")
        insight = build_insight(field, summary, apps, rows, args.top)

    report = render_report(field, summary, apps, rows, labels, args.top, insight)
    (d / "report.md").write_text(report, encoding="utf-8")
    print(f"완료 -> {d / 'report.md'}, {d / 'summary.csv'}")


if __name__ == "__main__":
    main()

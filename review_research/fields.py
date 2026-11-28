"""분석 대상 분야 정의.

각 분야는 Play 스토어 검색 키워드 목록과 (선택) 꼭 포함할 앱 ID 목록을 가진다.
키워드는 실제 사용자가 검색할 법한 표현으로 넣고, 결과를 보며 계속 다듬는다.
"""

FIELDS = {
    1: {
        "slug": "01_life",
        "name": "생활 관리",
        "keywords": ["할일 관리", "투두리스트", "습관 만들기", "루틴 관리", "습관 트래커",
                     "소모품 교체 알림", "교체 주기 알림", "메모 앱", "체크리스트"],
        "include_apps": [],
    },
    2: {
        "slug": "02_car",
        "name": "차량·이동",
        "keywords": ["차계부", "주유 기록", "주차 위치", "주유소 가격 비교", "하차 알림", "자동차 정비 기록"],
        "include_apps": [],
    },
    3: {
        "slug": "03_money",
        "name": "돈 관리 (가계부 제외)",
        "keywords": ["더치페이", "정산", "회비 관리", "모임 통장 관리", "구독 관리", "정기결제 관리"],
        "include_apps": [],
    },
    4: {
        "slug": "04_family",
        "name": "가족·육아",
        "keywords": ["육아 기록", "수유 기록", "가족 일정 공유", "가족 캘린더", "용돈 기입장", "아이 용돈 관리"],
        "include_apps": [],
    },
    5: {
        "slug": "05_pet",
        "name": "반려동물",
        "keywords": ["반려동물 기록", "강아지 건강 기록", "고양이 기록", "강아지 산책", "펫 다이어리", "반려동물 접종"],
        "include_apps": [],
    },
    6: {
        "slug": "06_home",
        "name": "집·주거",
        "keywords": ["관리비", "집안일 분담", "집안일 관리", "가전 보증서", "청소 루틴", "자취 관리"],
        "include_apps": [],
    },
    7: {
        "slug": "07_study",
        "name": "공부·자기계발",
        "keywords": ["단어장", "영단어 암기", "공부 타이머", "공부 시간 기록", "자격증 공부", "뽀모도로"],
        "include_apps": [],
    },
    8: {
        "slug": "08_shopping",
        "name": "쇼핑·소비",
        "keywords": ["최저가 알림", "가격 추적", "기프티콘 관리", "쿠폰 관리", "중고거래 판매 관리"],
        "include_apps": [],
    },
    9: {
        "slug": "09_hobby",
        "name": "취미 기록",
        "keywords": ["낚시 기록", "조행기", "캠핑 기록", "골프 스코어", "러닝 기록", "수집품 관리"],
        "include_apps": [],
    },
    10: {
        "slug": "10_biz",
        "name": "1인 사업·현장 업무",
        "keywords": ["견적서 앱", "거래명세서", "작업 일지", "고객 관리", "현장 사진 정리", "출장 일지"],
        "include_apps": [],
    },
    11: {
        "slug": "11_travel",
        "name": "여행",
        "keywords": ["여행 일정", "여행 플래너", "여행 경비 정산", "여행 가계부", "여행 체크리스트"],
        "include_apps": [],
    },
    12: {
        "slug": "12_health",
        "name": "건강·운동",
        "keywords": ["운동 기록", "헬스 기록", "식단 기록", "물 마시기 알림", "복약 알림"],
        "include_apps": [],
    },
}


def get_field(key: str | int) -> dict:
    """번호(1) 또는 slug(01_life)로 분야를 찾는다."""
    if str(key).isdigit():
        return FIELDS[int(key)]
    for f in FIELDS.values():
        if f["slug"] == key:
            return f
    raise KeyError(f"알 수 없는 분야: {key}")

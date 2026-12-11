from app.parsing.base import to_spoken
from app.parsing.extract import parse_markdown
from app.parsing.extract import parse_plain_lines
from app.parsing.rules import blocks_to_questions, question_score, time_hint

def texts(qs):
    return [q.text for q in qs]


def test_question_score():
    assert question_score("왜 우리 회사인가?") > 0.9
    assert question_score("자기소개 해보시겠어요") > 0.9
    assert question_score("술은 하시나요? 괜찮으니까 솔직하게") > 0.8
    assert question_score("1분 자기소개") >= 0.6
    assert question_score("30~50분, 면접관 2~3명") < 0.5


def test_time_hint():
    assert time_hint("1분 자기소개") == 60
    assert time_hint("What kind of colleague do you want to be? (40초)") == 40
    assert time_hint("왜 우리 회사인가?") is None


def test_spoken():
    assert to_spoken("지원동기 (왜 이 회사, 왜 이 직무)") == "지원동기에 대해 말씀해 주세요."
    assert to_spoken("1분 자기소개").endswith("부탁드립니다.")
    assert to_spoken("왜 그 방식을 골랐나?", "캡스톤 프로젝트").startswith("캡스톤 프로젝트 관련 질문입니다.")


def test_markdown_heading_table_followups():
    md = """## 1. 지원동기
| # | 질문 | 출처 |
|---|---|---|
| 1 | 왜 우리 회사인가? | [5F] |
| ↳ | 기회란? | [5F] |

## 2. 경험
### K1. 1분 자기소개
**키워드: 동아리 / 센서 교체 / 30%**

안녕하세요, 스크립트 본문입니다.
"""
    qs = blocks_to_questions(parse_markdown(md), loose_items=False)
    assert texts(qs) == ["왜 우리 회사인가?", "1분 자기소개"]
    assert qs[0].followups == ["기회란?"]
    assert qs[0].category == "지원동기"
    assert qs[1].keywords == ["동아리", "센서 교체", "30%"]
    assert "스크립트 본문" in qs[1].script
    assert qs[1].answer_seconds == 60


def test_table_context_and_topic_heading():
    md = """## 2순위
### 7. 기술 기초
| 소재 | 예상 질문 | 답변 축 |
|---|---|---|
| 캡스톤 | 왜 그 방식을 골랐나? | 비용과 일정 |
"""
    qs = blocks_to_questions(parse_markdown(md), loose_items=False)
    assert texts(qs) == ["왜 그 방식을 골랐나?"]
    assert qs[0].context == "캡스톤" and qs[0].script == "비용과 일정"
    assert qs[0].category == "기술 기초"  # 내용 없이 표가 오는 제목은 카테고리


def test_md_checklist_items_are_disabled_candidates():
    md = "## 체크\n- 영어: 결론부터, 이유 두 개, 숫자 하나\n"
    qs = blocks_to_questions(parse_markdown(md), loose_items=False)
    assert all(not q.enabled for q in qs)


def test_plain_dash_list_with_notes():
    lines = ["*면접 1차", "-자기소개", "-단점 영어로", "-고객응대 경험 -> 카페 아르바이트", "-다른 곳도 지원했냐"]
    qs = blocks_to_questions(parse_plain_lines(lines))
    assert texts(qs) == ["자기소개", "단점 영어로", "고객응대 경험", "다른 곳도 지원했냐"]
    assert qs[2].script == "카페 아르바이트"
    assert qs[0].category == "면접 1차"


def test_plain_label_lines_and_followups():
    lines = ["질문 1. 면접관 A:", "준비해오신 자기소개 해보시겠어요?", "질문 2. 면접관 B",
             "협업으로 성과를 낸 경험이 있으면 말해주세요", "질문 2 + a 면접관 B",
             "그런 것 말고 다른 경험은 있나요?", "7. 술은 하시나요? 괜찮으니까 솔직하게"]
    qs = blocks_to_questions(parse_plain_lines(lines))
    assert texts(qs)[0] == "준비해오신 자기소개 해보시겠어요?"
    assert qs[1].followups == ["그런 것 말고 다른 경험은 있나요?"]
    assert texts(qs)[-1].startswith("술은")

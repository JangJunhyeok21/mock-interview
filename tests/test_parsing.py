from pathlib import Path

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


# ---------------------------------------------------------------- 꼬리질문 형식 · 양식 파일
from app.parsing.extract import merge_pdf_rows, parse_markdown, parse_plain_lines  # noqa: E402
from app.parsing.rules import blocks_to_questions, parse_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _plain(lines):
    return blocks_to_questions(parse_plain_lines(lines))


def test_sub_numbered_followups_attach_to_parent():
    qs = _plain(["Q20  설계 실수로 일정이 지연되면 가장 먼저 무엇을 하겠습니까?", "20-1.  책임 문제가 불거지면요?",
                 "20-2.  숨기고 싶지는 않을까요?", "Q21  가장 치열하게 고민한 기술 문제는?", "21-1.  원인은 어떻게 찾았습니까?"])
    assert [q.text for q in qs] == ["설계 실수로 일정이 지연되면 가장 먼저 무엇을 하겠습니까?", "가장 치열하게 고민한 기술 문제는?"]
    assert qs[0].followups == ["책임 문제가 불거지면요?", "숨기고 싶지는 않을까요?"]
    assert qs[1].followups == ["원인은 어떻게 찾았습니까?"]


def test_parenthesis_numbered_items_under_label_are_followups():
    qs = _plain(["Q01. 1분 자기소개를 해주세요.", "1) 직접 맡은 일은 무엇인가요?", "2) 직무에 어떻게 도움이 될까요?",
                 "Q02. 왜 이 회사인가요?"])
    assert len(qs) == 2
    assert qs[0].followups == ["직접 맡은 일은 무엇인가요?", "직무에 어떻게 도움이 될까요?"]


def test_inline_followup_chain_and_arrow_memo():
    qs = _plain(["Q3. 팀원과 의견이 달랐던 경험", "└ 상대가 고집한 이유는? └ 본인이 양보한 부분은?",
                 "└ 개선한 뒤 결과는? → 수치는 기록하지 못했다고 답하기"])
    q = qs[0]
    assert q.followups == ["상대가 고집한 이유는?", "본인이 양보한 부분은?", "개선한 뒤 결과는?"]
    assert "수치는 기록하지 못했다" in q.script


def test_schedule_lines_are_not_questions():
    qs = _plain(["30분 진행 예시", "1. 자기소개와 지원동기: 5분", "2. 협업과 갈등 경험: 10분", "Q01. 1분 자기소개를 해주세요."])
    assert [q.text for q in qs] == ["1분 자기소개를 해주세요"]


def test_markdown_directive_lines_are_not_merged():
    md = "## 오프닝\n\n### 1. 자기소개를 해 주세요.\n시간: 60초\n키워드: 강점, 경험\n↳ 한 줄로 정의하면요?\n\n메모 문단\n"
    q = blocks_to_questions(parse_markdown(md))[0]
    assert q.answer_seconds == 60
    assert q.keywords == ["강점", "경험"]
    assert q.followups == ["한 줄로 정의하면요?"]
    assert q.script == "메모 문단"


def test_pdf_rows_merge_wrapped_numbered_question_across_blocks():
    rows = [("Q20  본인의 설계 실수로 후공정 일정이 지연되었다면 가장 먼저 어떤 조치를", 1), ("취하겠습니까?", 2),
            ("20-1.  책임 문제가 불거지면요?", 3), ("지식 수준이 다른 사람에게 복잡한 내용을 설명한 경험", 4),
            ("동아리 후배 대상 세미나를 열었다", 5)]
    out = merge_pdf_rows(rows)
    assert out[0].endswith("어떤 조치를 취하겠습니까?")
    assert "세미나" not in out[2]


def test_template_files_parse_as_documented():
    for name in ("question_template.md", "question_template.txt"):
        qs = parse_file(ROOT / "examples" / name)
        assert len(qs) == 5, name
        assert [q.category for q in qs] == ["오프닝", "오프닝", "경험", "경험", "직무"], name
        assert qs[0].answer_seconds == 60 and qs[2].answer_seconds == 90, name
        assert qs[0].keywords == ["직무 연결", "대표 경험", "입사 후 역할"], name
        assert [len(q.followups) for q in qs] == [2, 2, 2, 1, 0], name

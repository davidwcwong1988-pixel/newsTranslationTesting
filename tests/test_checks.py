import io
import time

import pytest
from docx import Document

from app.accuracy import chrf, compare
from app.documents import join_sentences, read_units, split_sentences, write_units
from app.domain import TargetLang
from app.numbers import conversions, missing_numbers
from app.qa import check, mixed_terms, wrong_script
from app.terms import Term, TermFileError, TermIndex, parse_termbase, quote_horses
from app.tm import Memory, analyse, export_tmx, parse_tmx

HK = TargetLang.TRADITIONAL_HK


@pytest.mark.parametrize("source, target", [
    ("sold for HK$1.2 billion", "以12億港元售出"),
    ("a $1.26 million fine", "罰款126萬元"),
    ("$2.4 trillion market", "2.4萬億元市場"),
    ("350 million people", "3億5千萬人"),
    ("in Q3 2026", "2026年第三季"),
    ("fell to 9.4% from 12.8%", "由12.8%跌至9.4%"),
    ("12 people", "十二人"),
    ("1,200 staff", "1200名員工"),
    ("the year 2026", "二〇二六年"),
    ("1200m is too long", "1200米太長"),
    ("a G1/Example Cup victory", "於範例盃稱霸"),
    ("a US$5m prize", "500萬美元獎金"),
    ("1st; Amber Kite", "首選：「琥珀風箏」"),
    ("3rd; Copper Bell", "季軍：「銅鐘」"),
])
def test_equal_numbers_pass(source, target):
    assert missing_numbers(source, target) == []


@pytest.mark.parametrize("source, target", [
    ("sold for HK$1.2 billion", "以1.2億港元售出"),
    ("sold for HK$1.2 billion", "以120億港元售出"),
    ("fell to 9.4%", "跌至9.5%"),
])
def test_wrong_numbers_are_caught(source, target):
    assert missing_numbers(source, target)


@pytest.mark.parametrize("source, expected", [
    ("HK$1.2 billion", "12億"), ("350 million", "3.5億"), ("$1.26 million", "126萬"), ("2.4 trillion", "2.4萬億"),
])
def test_conversions_satisfy_the_check(source, expected):
    assert list(conversions(source, True).values()) == [expected]
    assert missing_numbers(source, expected) == []


def test_script_check():
    assert wrong_script("這個国家", HK) == "国"
    assert wrong_script("他看着后面的台灣", HK) == ""
    assert wrong_script("这个國家", TargetLang.SIMPLIFIED) == "國"
    assert wrong_script("香港打吡由坂本策騎", HK) == ""


def test_script_check_accepts_the_spelling_of_a_listed_name():
    hits = TermIndex([Term("Example Lamp", "範例燈胆", termbase="Co")]).find("Example Lamp won again")
    assert check("Example Lamp won again", "範例燈胆再勝", HK, hits) == []
    issues = check("Example Lamp won again", "範例燈胆发力再勝", HK, hits)
    assert [i.message for i in issues] == ["Simplified characters found: 发"]


def test_longest_term_wins_and_specific_list_wins():
    index = TermIndex([
        Term("Harbour Point", "海港匯", termbase="Co"), Term("Harbour Point Tower", "海港匯大樓", termbase="Co"),
        Term("Harbour Point", "海港坊", termbase="Proj", level="project"),
    ])
    assert [h.term.target for h in index.find("Harbour Point Tower opened")] == ["海港匯大樓"]
    hit = index.find("At harbour point today")[0]
    assert (hit.term.target, hit.ambiguous) == ("海港坊", False)


def test_acronym_does_not_match_a_word():
    index = TermIndex([Term("US", "美國")])
    assert index.find("They told us") == []
    assert len(index.find("The US said")) == 1


def test_names_match_by_capitals_plurals_and_possessives():
    index = TermIndex([Term("Time Warp", "時間扭曲", kind="Horse"), Term("bond", "債券"), Term("Deep Impact", "", japanese="大震撼")])
    assert index.find("It felt like a time warp") == []
    assert [h.text for h in index.find("Time Warp's rivals sold bonds. Deep Impact won.")] == ["Time Warp", "bonds", "Deep Impact"]


def test_a_name_without_chinese_stays_in_english():
    lists = [Term("Amber Kite", "", aliases=("Amber Kyte",), kind="Horse", japanese="アンバーカイト"), Term("Amber", "琥珀", kind="Horse"), Term("Sunday", "", kind="Horse")]
    source = "Amber Kite won on Sunday"
    hits = TermIndex(lists).find(source)
    assert [h.text for h in hits] == ["Amber Kite", "Sunday"]  # not Amber, a different horse
    def found(target):
        return [(i.severity, i.needs_human, "アンバーカイト" in i.message) for i in check(source, target, HK, hits)]
    assert found("Amber Kite周日勝出") == [("info", False, True)]
    assert found("Amber Kyte周日勝出") == [("info", False, True)]
    assert found("琥珀風箏周日勝出") == [("info", True, True)]
    other = TermIndex([*lists, Term("Amber Kite", "琥珀風箏", kind="Horse", termbase="b")])
    assert other.find(source)[0].allowed == ("琥珀風箏",)


def test_names_left_in_english_do_not_look_like_an_omission():
    source = "Selections are Amber Kite, Copper Lantern, Quiet Harbour, Northern Quay and Silver Reed"
    assert check(source, "首選Amber Kite、Copper Lantern、Quiet Harbour、Northern Quay及Silver Reed", HK, []) == []
    assert [i.category for i in check(source, "首選五駒", HK, [])] == ["omission"]


def test_horse_names_get_quotes_once():
    hits = TermIndex([Term("Amber Kite", "琥珀風箏", kind="Horse"), Term("Dubai", "杜拜", kind="Place")]).find("Amber Kite in Dubai")
    assert quote_horses("琥珀風箏與「琥珀風箏」在杜拜", hits) == "「琥珀風箏」與「琥珀風箏」在杜拜"


def test_leftover_english_is_caught():
    source = "She disliked the wide barrier at the ABC Mile"
    assert [i.category for i in check(source, "牠在ABC一哩賽不喜歡wide檔位", HK, [])] == ["untranslated"]
    assert check(source, "牠在ABC一哩賽不喜歡外檔", HK, []) == []
    assert [i.category for i in check("The jockey rode Copper Lantern", "騎師(Jockey)策騎Copper Lantern", HK, [])] == ["untranslated"]
    assert check("The jockey rode Copper Lantern", "騎師策騎Copper Lantern", HK, []) == []


def test_accuracy_against_a_reference():
    assert chrf("利率上升", "利率上升") == pytest.approx(100)
    assert chrf("利率上升", "天氣很好") == 0
    assert chrf("利率今日上升", "利率上升") > chrf("今日加息", "利率上升")
    terms = TermIndex([Term("Dubai", "杜拜"), Term("Meydan", "美丹"), Term("Gulf", "海灣")])
    result = compare("在杜拜", "在杜拜美丹", ["Meydan in Dubai, Gulf"], terms)
    assert (result["names"], result["missing_names"]) == (2, ["Meydan"])


def test_large_lists_stay_fast():
    index = TermIndex([Term(f"Lucky Star {i}", f"星{i}", kind="Horse") for i in range(100_000)])
    begin = time.perf_counter()
    for _ in range(200):
        assert [h.term.target for h in index.find("Then Lucky Star 99999 beat Lucky Star 5 on Sunday")] == ["星99999", "星5"]
    assert time.perf_counter() - begin < 1


def test_conflicting_entries_go_to_a_person():
    hits = TermIndex([Term("bank", "銀行"), Term("bank", "河岸")]).find("The bank")
    assert [i.needs_human for i in check("The bank", "銀行", HK, hits)] == [True]


def test_term_and_placeholder_checks():
    index = TermIndex([Term("settlement", "交收", accepted=("結算",)), Term("Northwind", "Northwind", dnt=True)])
    source = "Northwind settlement for {name}"
    assert check(source, "Northwind 為 {name} 進行結算", HK, index.find(source)) == []
    found = check(source, "北風為客戶和解", HK, index.find(source))
    assert sorted(i.category for i in found) == ["placeholder", "terminology", "terminology"]


def test_mixed_accepted_names_are_flagged_once():
    index = TermIndex([Term("settlement", "交收", accepted=("結算",))])
    hits = index.find("settlement")
    assert list(mixed_terms([(1, "交收", hits), (2, "結算", hits)])) == [2]
    assert mixed_terms([(1, "交收", hits), (2, "交收", hits)]) == {}


def test_termbase_upload_reports_problems():
    data = "English,Chinese,Japanese,Do not translate\nbank,銀行,,\nbank,河岸,,\nDeep Impact,,ディープインパクト,\n,無,,\nACME,,,yes\n".encode("utf-8-sig")
    parsed = parse_termbase("t.csv", data)
    assert [t.target for t in parsed.terms] == ["銀行", "河岸", "", "ACME"]
    assert parsed.terms[2].japanese == "ディープインパクト"
    assert len(parsed.warnings) == 3
    with pytest.raises(TermFileError):
        parse_termbase("t.csv", b"foo,bar\n1,2")


def test_sentences():
    assert split_sentences('"We wait," said Mr. Chan of the U.S. unit. He paid $1.5 million. Why?') == [
        '"We wait," said Mr. Chan of the U.S. unit.', "He paid $1.5 million.", "Why?"]
    assert join_sentences(["你好。", "再見。"]) == "你好。再見。"


def test_memory_matches_and_analysis():
    memory = Memory({"The bank cut rates by 25 points on Monday.": "甲"})
    assert memory.best("The bank  cut rates by 25 points on Monday.")[0].percent == 100
    assert 75 <= memory.best("The bank cut rates by 50 points on Monday.")[0].percent < 100
    assert memory.best("Rain is expected.") == []
    report = {b["band"]: b["segments"] for b in analyse(["New one here", "New one here"], memory)}
    assert (report["New"], report["Repetitions"]) == (1, 1)


def test_tmx_round_trip_keeps_scripts_apart():
    units = {"A & B": "甲<乙"}
    data = export_tmx(units, "zh-HK")
    assert parse_tmx(data, "zh-HK") == units
    assert parse_tmx(data, "zh-CN") == {}


def test_docx_keeps_structure():
    doc = Document()
    p = doc.add_paragraph("Hello ")
    p.add_run("world").bold = True
    p.add_run("\tTabbed")
    doc.add_table(1, 1).cell(0, 0).text = "Cell"
    doc.sections[0].header.paragraphs[0].text = "Head"
    raw = io.BytesIO()
    doc.save(raw)
    units = read_units("a.docx", raw.getvalue())
    assert units == ["Hello world", "Tabbed", "Cell", "Head"]
    out = write_units("a.docx", raw.getvalue(), {0: "你好世界", 2: "格", 3: "頁首"})
    assert read_units("a.docx", out) == ["你好世界", "Tabbed", "格", "頁首"]


def test_a_mark_replaces_what_the_lists_say_about_the_same_words():
    lists = TermIndex([Term("Deep Wave", "深浪", kind="Horse"), Term("Deep Wave Cup", "深浪盃", kind="Race")])
    marked = lists.marked([Term("deep wave", "大浪", kind="Horse", mark=7), Term("Lantern", "Lantern", dnt=True, mark=8)])
    text = "Deep Wave won the Deep Wave Cup from Lantern."
    assert [(h.text, h.allowed, h.term.mark) for h in marked.find(text)] == [
        ("Deep Wave", ("大浪",), 7), ("Deep Wave Cup", ("深浪盃",), 0), ("Lantern", ("Lantern",), 8)]
    assert [h.allowed for h in lists.find(text)] == [("深浪",), ("深浪盃",)]


@pytest.mark.parametrize("term, target, right", [
    (Term("Deep Wave", "深浪", accepted=("大浪",), kind="Horse"), "大浪勝出。", True),
    (Term("Deep Wave", "深浪", kind="Horse"), "深海浪勝出。", False),
    (Term("Deep Wave", "", kind="Horse"), "Deep Wave勝出。", True),
    (Term("Deep Wave", "", kind="Horse"), "深浪勝出。", False),
    (Term("Deep Wave", "Deep Wave", dnt=True), "深浪勝出。", False),
    (Term("Deep", "Deep", dnt=True, mark=1), "深勝出。", False),
    (Term("Deep", "", kind="Horse"), "深勝出。", None),  # may be an ordinary word
    (Term("won", "勝出", mark=1), "深浪贏了。", False),
    (Term("won", "勝出"), "深浪贏了。", None),  # wording, not a name
    (Term("Deep Wave", "深浪", soft=True), "大浪勝出。", None),
])
def test_which_names_count_in_the_entity_score(term, target, right):
    [hit] = TermIndex([term]).find("Deep Wave won.")
    assert (hit.right_in(target) if hit.counts else None) is right

"""The reviewed query sheet: only marked rows are searched, orphan variants stand alone."""
from answermap.aiaudit import read_query_sheet, write_query_sheet


def test_round_trip_keeps_only_marked_rows(tmp_path):
    rows = [
        {"use": "x", "query": "agv vs amr", "source": "AI proposal", "article_id": "a1", "kind": "main"},
        {"use": "", "query": "distinguishing autonomous and guided vehicles", "source": "AI proposal",
         "article_id": "a1", "kind": "variant", "variant_of": "agv vs amr"},
        {"use": "x", "query": "difference between agv and amr", "source": "AI proposal", "article_id": "a1",
         "kind": "variant", "variant_of": "agv vs amr"},
        {"use": "x", "query": "What does AMR stand for?", "source": "Google: People also ask for 'agv vs amr'",
         "article_id": "", "kind": "main"},
        {"use": "x", "query": "amr safety standards", "kind": "variant", "variant_of": "dropped query"},
    ]
    path = tmp_path / "q.csv"
    write_query_sheet(rows, path)
    got = read_query_sheet(path)
    assert [q["query"] for q in got] == ["agv vs amr", "difference between agv and amr",
                                         "What does AMR stand for?", "amr safety standards"]
    assert got[1]["variant_of"] == "agv vs amr"
    assert got[2]["article_id"] is None
    assert got[3]["kind"] == "main" and got[3]["variant_of"] is None

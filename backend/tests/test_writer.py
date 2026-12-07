"""The writer's citation bookkeeping: numbering sources and catching invented ones."""

from app.agents.writer import Point, Section, WrittenAnswer, build_notes, finalize
from app.providers.base import AnswerSegment, Citation, ResearchResult, Source, Usage

A = Source(url="https://a.gov", title="A", page_age="2026-11-01")
B = Source(url="https://b.org", title="B")


def result(*segments: AnswerSegment, sources: list[Source]) -> ResearchResult:
    return ResearchResult(
        provider="anthropic", model="m", segments=list(segments), sources=sources, usage=Usage()
    )


def cite(source: Source, quote: str = "q") -> Citation:
    return Citation(url=source.url, title=source.title, cited_text=quote)


def test_sources_are_numbered_once_across_researchers() -> None:
    notes, sources = build_notes(
        [
            ("Q1", result(AnswerSegment(text="Fact one.", citations=[cite(A)]), sources=[A])),
            (
                "Q2",
                result(
                    AnswerSegment(text="Fact two.", citations=[cite(B), cite(A, "q2")]),
                    AnswerSegment(text=" Uncited opinion."),
                    sources=[A, B],
                ),
            ),
        ]
    )
    assert [(s.id, s.url) for s in sources] == [(1, A.url), (2, B.url)]
    assert sources[0].page_age == "2026-11-01"
    assert sources[0].quotes == ["q", "q2"]
    assert "Fact one.[S1]" in notes
    assert "Fact two.[S2][S1]" in notes
    assert "[S1] A (https://a.gov), updated 2026-11-01" in notes


def test_uncited_search_results_are_not_offered_to_the_writer() -> None:
    _, sources = build_notes([("Q", result(AnswerSegment(text="x"), sources=[A, B]))])
    assert sources == []


def test_finalize_drops_invented_ids_and_keeps_shared_numbers() -> None:
    _, sources = build_notes(
        [("Q", result(AnswerSegment(text="x", citations=[cite(A), cite(B)]), sources=[A, B]))]
    )
    answer = WrittenAnswer(
        headline="h",
        sections=[
            Section(
                heading="s",
                points=[
                    Point(text="uses B first", source_ids=[2, 7]),
                    Point(text="then A", source_ids=[1, 2]),
                    Point(text="no source", source_ids=[]),
                ],
            )
        ],
        disagreements=[],
        caveats=[],
        next_steps=[],
        professional_questions=[],
    )
    final = finalize(answer, sources)
    points = final.answer.sections[0].points
    # Numbers stay as in the notes, so every agent and the UI share one source list.
    assert [p.source_ids for p in points] == [[2], [1, 2], []]
    assert [(s.id, s.url) for s in final.sources] == [(1, A.url), (2, B.url)]
    assert final.unsupported_citations == 1
    assert final.uncited_points == 1


def test_figures_normalize_and_skip_single_digits() -> None:
    from app.agents.writer import figures

    assert figures("Costs $9,000 to $18,000 at 7.50% in 2026, over 3 years") == {
        "9000",
        "18000",
        "7.5",
        "2026",
    }


def test_unquoted_figures_counts_points_whose_numbers_no_quote_has() -> None:
    from app.agents.writer import SourceRef, unquoted_figures

    sources = [SourceRef(id=1, url="https://a.gov", title="A", quotes=["The APR is 7.62 percent."])]
    points = [
        Point(text="The average APR is 7.62%.", source_ids=[1]),  # backed
        Point(text="Averages are 7.36% to 7.62%.", source_ids=[1]),  # 7.36 is not quoted
        Point(text="We estimate 12% savings.", source_ids=[]),  # uncited: not checked
    ]
    assert unquoted_figures(points, sources) == 1


def test_notes_show_each_sources_quotes_to_the_writer() -> None:
    notes, _ = build_notes(
        [
            (
                "Q",
                result(
                    AnswerSegment(
                        text="Fact.",
                        citations=[Citation(url=A.url, title=A.title, cited_text="exact words")],
                    ),
                    sources=[A],
                ),
            )
        ]
    )
    assert 'quote: "exact words"' in notes.split("## Sources")[1]

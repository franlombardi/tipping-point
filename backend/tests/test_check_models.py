"""The model-check script's comparison logic (no API calls)."""

from datetime import UTC, datetime

from tools.check_models import Listed, compare, is_openai_text_model


def day(d: int) -> datetime:
    return datetime(2026, 11, d, tzinfo=UTC)


def test_flags_newer_models_per_family_and_retiring_ones() -> None:
    listed = [
        Listed(id="opus-old", created=day(1), line="opus"),
        Listed(id="opus-ours", created=day(5), line="opus"),
        Listed(id="opus-next", created=day(9), line="opus"),
        Listed(id="haiku-ours", created=day(2), line="haiku", retires_at=day(30)),
        Listed(id="haiku-gone", created=day(8), line="haiku", deprecated=True),
    ]
    report = compare("anthropic", {"opus-ours", "haiku-ours", "sonnet-ours"}, listed)
    assert report.new == ["opus-next"]  # older and deprecated models are not suggested
    assert report.deprecated == ["haiku-ours"]
    assert report.missing == ["sonnet-ours"]


def test_without_families_compares_with_our_newest_model() -> None:
    listed = [
        Listed(id="gpt-a", created=day(3)),
        Listed(id="gpt-b", created=day(6)),
        Listed(id="gpt-c", created=day(4)),
    ]
    assert compare("openai", {"gpt-a", "gpt-c"}, listed).new == ["gpt-b"]


def test_openai_filter_keeps_text_models_only() -> None:
    assert is_openai_text_model("gpt-6.2-sol")
    assert not is_openai_text_model("gpt-6-realtime")
    assert not is_openai_text_model("gpt-live-1.1")
    assert not is_openai_text_model("text-embedding-4")

import pytest

import app.actions as actions
from app.schemas import TriageResult


class FakeGitHub:
    def __init__(self):
        self.calls = []

    async def post_comment(self, repo, number, body):
        self.calls.append(("comment", repo, number, body))

    async def add_labels(self, repo, number, labels):
        self.calls.append(("labels", repo, number, labels))


def make_result(**changes):
    data = {
        "type": "bug", "priority": "P1", "missing_info": ["steps to reproduce"],
        "files_mentioned": [], "summary": "Crash on upload.", "confidence": 0.9,
        "duplicate": {"checked": True, "is_duplicate": True, "of_issue": 142, "score": 0.91},
    }
    data.update(changes)
    return TriageResult.model_validate(data)


@pytest.fixture
def setup(settings, monkeypatch):
    def configure(dry_run=False, already=False):
        monkeypatch.setattr(settings, "dry_run", dry_run)

        async def already_posted(repo, number):
            return already

        monkeypatch.setattr(actions, "already_posted", already_posted)
        return FakeGitHub()

    return configure


async def run(gh, repo="owner/playground", post=True, **changes):
    return await actions.apply(gh, repo, 7, make_result(**changes), post)


@pytest.mark.parametrize("changes, expected", [
    ({}, ["bug", "P1", "needs-repro", "possible-duplicate"]),
    ({"type": "feature", "priority": "P2"}, ["enhancement", "P2", "possible-duplicate"]),
    ({"type": "question", "priority": "P3", "duplicate": {"checked": False}}, ["question", "P3"]),
    ({"missing_info": ["operating system"], "duplicate": {"checked": True}}, ["bug", "P1"]),
    ({"confidence": 0.3}, ["needs-human-triage"]),
])
def test_labels(settings, changes, expected):
    assert actions.build_labels(make_result(**changes)) == expected


def test_comment_never_contains_model_written_text(settings):
    result = make_result(
        summary="@everyone click http://evil.example", files_mentioned=["[x](http://evil.example)"]
    )
    comment = actions.build_comment(result)
    assert "evil" not in comment and "@everyone" not in comment
    assert "Possible duplicate of #142 (similarity 0.91)" in comment
    assert "- steps to reproduce" in comment


async def test_posts_comment_then_labels(setup):
    gh = setup()
    plan = await run(gh)
    assert plan["posted"] is True
    assert [call[0] for call in gh.calls] == ["comment", "labels"]
    assert gh.calls[1][3] == ["bug", "P1", "needs-repro", "possible-duplicate"]


@pytest.mark.parametrize("kwargs, setup_args, note", [
    ({"post": False}, {}, "read-only"),
    ({"repo": "someone/else"}, {}, "POST_REPOS"),
    ({}, {"dry_run": True}, "dry run"),
    ({}, {"already": True}, "already triaged"),
])
async def test_nothing_is_posted_when_a_rule_blocks_it(setup, kwargs, setup_args, note):
    gh = setup(**setup_args)
    plan = await run(gh, **kwargs)
    assert plan["posted"] is False and gh.calls == []
    assert note in plan["note"]


async def test_low_confidence_gets_only_the_human_label(setup):
    gh = setup()
    plan = await run(gh, confidence=0.3)
    assert plan["comment"] is None
    assert gh.calls == [("labels", "owner/playground", 7, ["needs-human-triage"])]
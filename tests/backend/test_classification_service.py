"""End-to-end classification (use cases UC-21, UC-22, UC-58, UC-80).

Covers the wiring the two halves depend on: that the gate actually saves money,
that the three inputs are all stored, that history accumulates, and that a
formula change can be applied retroactively.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.enums import KeywordType
from backend.models.classification import ClassificationResult
from backend.models.occupation import Keyword, Occupation
from backend.models.server import DiscordServer, ServerOccupation
from backend.services.classification_service import ClassificationService
from classification.ai.base import (
    AIClassifier,
    ClassificationRequest,
    ClassificationVerdict,
    Relevance,
)
from classification.ai.errors import ClassifierUnavailable
from classification.ai.null_classifier import NullClassifier
from classification.scoring import (
    ABSTAINED_CEILING,
    CONTRADICTED_CEILING,
    derive_relevance_score,
)


class _StubClassifier(AIClassifier):
    """Returns a fixed verdict and records what it was asked."""

    name = "stub"

    def __init__(
        self, verdict: ClassificationVerdict | None = None, error: Exception | None = None
    ) -> None:
        self.verdict = verdict
        self.error = error
        self.requests: list[ClassificationRequest] = []

    @property
    def is_configured(self) -> bool:
        return True

    @property
    def model(self) -> str:
        return "stub-model"

    async def classify(self, request: ClassificationRequest) -> ClassificationVerdict:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return self.verdict or ClassificationVerdict.skipped("no verdict configured")


def _relevant(score: int = 90, confidence: float = 0.9) -> ClassificationVerdict:
    return ClassificationVerdict(
        relevance=Relevance.RELEVANT,
        score=score,
        confidence=confidence,
        occupations=("Warehouse Worker",),
        industry="Warehouse / Logistics",
        country="United States",
        language="English",
        reason="Names warehouse employees explicitly.",
        model="stub-model",
        prompt_tokens=900,
        completion_tokens=110,
        raw={"relevance": "relevant", "score": score},
    )


async def _setup(
    session: AsyncSession, *, name: str, description: str | None = None
) -> tuple[DiscordServer, Occupation]:
    occupation = Occupation(name="Warehouse Worker", category="Logistics")
    session.add(occupation)
    await session.flush()
    session.add_all(
        [
            Keyword(
                occupation_id=occupation.id,
                keyword="warehouse workers",
                keyword_type=KeywordType.PRIMARY,
                priority=9,
            ),
            Keyword(
                occupation_id=occupation.id,
                keyword="amazon",
                keyword_type=KeywordType.COMPANY,
                priority=8,
            ),
        ]
    )
    server = DiscordServer(
        name=name, description=description, keyword_score=0, relevance_score=0
    )
    session.add(server)
    await session.flush()
    return server, occupation


def _service(
    session: AsyncSession, classifier: AIClassifier, **overrides: object
) -> ClassificationService:
    settings = Settings(ai_min_keyword_score=30, **overrides)  # type: ignore[arg-type]
    return ClassificationService(session, classifier, settings=settings)


# ---------------------------------------------------------------------------
# The gate (use case UC-58)
# ---------------------------------------------------------------------------


async def test_a_weak_candidate_is_never_sent_to_the_model(
    db_session: AsyncSession,
) -> None:
    server, occupation = await _setup(
        db_session, name="Anime Club", description="Anime and manga fandom."
    )
    classifier = _StubClassifier(_relevant())

    outcome = await _service(db_session, classifier).classify_server(
        server, occupation=occupation
    )

    assert classifier.requests == []
    assert outcome.used_ai is False
    assert "below the 30 threshold" in (outcome.ai_skipped_reason or "")


async def test_a_strong_candidate_is_sent(db_session: AsyncSession) -> None:
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )
    classifier = _StubClassifier(_relevant())

    outcome = await _service(db_session, classifier).classify_server(
        server, occupation=occupation
    )

    assert len(classifier.requests) == 1
    assert outcome.used_ai is True


async def test_the_model_receives_the_page_context_not_just_the_name(
    db_session: AsyncSession,
) -> None:
    """Page text usually carries more signal than the invite itself."""
    server, occupation = await _setup(
        db_session,
        name="Night Crew",
        description="Warehouse workers at Amazon, talking about shifts.",
    )
    classifier = _StubClassifier(_relevant())

    await _service(db_session, classifier).classify_server(
        server,
        occupation=occupation,
        page_title="Best discord servers for warehouse staff",
        context="This server is for warehouse workers on the night shift.",
        query="amazon warehouse workers discord",
    )

    request = classifier.requests[0]
    assert request.context is not None
    assert request.source_title is not None
    assert request.target_occupation == "Warehouse Worker"


# ---------------------------------------------------------------------------
# All three inputs are stored (docs/CONVENTIONS.md section 7)
# ---------------------------------------------------------------------------


async def test_every_scoring_input_is_persisted(db_session: AsyncSession) -> None:
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )

    await _service(db_session, _StubClassifier(_relevant())).classify_server(
        server, occupation=occupation
    )

    assert server.keyword_score > 0
    assert server.ai_relevance_score == 90
    assert server.ai_confidence == pytest.approx(0.9)
    assert server.relevance_score > 0


async def test_a_skipped_ai_stage_leaves_its_fields_null_not_zero(
    db_session: AsyncSession,
) -> None:
    """Never classified and scored zero are different facts."""
    server, occupation = await _setup(db_session, name="Anime Club", description="Anime.")

    await _service(db_session, _StubClassifier(_relevant())).classify_server(
        server, occupation=occupation
    )

    assert server.ai_relevance_score is None
    assert server.ai_confidence is None
    assert server.keyword_score is not None


async def test_the_reason_the_ai_was_skipped_is_recorded(
    db_session: AsyncSession,
) -> None:
    """That the pipeline looked and declined to pay is worth keeping."""
    server, occupation = await _setup(db_session, name="Anime Club", description="Anime.")

    await _service(db_session, _StubClassifier(_relevant())).classify_server(
        server, occupation=occupation
    )

    record = (
        await db_session.execute(
            select(ClassificationResult).where(ClassificationResult.server_id == server.id)
        )
    ).scalar_one()
    assert record.ai_skipped_reason is not None
    assert record.model is None


# ---------------------------------------------------------------------------
# History accumulates (use case UC-80)
# ---------------------------------------------------------------------------


async def test_each_pass_is_appended_not_overwritten(db_session: AsyncSession) -> None:
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )
    service = _service(db_session, _StubClassifier(_relevant(score=90)))

    await service.classify_server(server, occupation=occupation)
    await service.classify_server(server, occupation=occupation)

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(ClassificationResult)
            .where(ClassificationResult.server_id == server.id)
        )
    ).scalar_one()
    assert count == 2


async def test_the_verbatim_model_response_is_kept(db_session: AsyncSession) -> None:
    """So a prompt change can be evaluated against what was actually returned."""
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )

    await _service(db_session, _StubClassifier(_relevant())).classify_server(
        server, occupation=occupation
    )

    record = (
        await db_session.execute(
            select(ClassificationResult).where(ClassificationResult.server_id == server.id)
        )
    ).scalar_one()
    assert record.classification_json is not None
    assert record.prompt_tokens == 900


# ---------------------------------------------------------------------------
# Failure handling
# ---------------------------------------------------------------------------


async def test_a_classifier_failure_does_not_lose_the_candidate(
    db_session: AsyncSession,
) -> None:
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )
    classifier = _StubClassifier(error=ClassifierUnavailable("provider down"))

    outcome = await _service(db_session, classifier).classify_server(
        server, occupation=occupation
    )

    assert outcome.used_ai is False
    # It keeps its keyword score and can be picked up by a later pass.
    assert server.keyword_score > 0
    assert server.relevance_score > 0
    assert "ClassifierUnavailable" in (outcome.ai_skipped_reason or "")


# ---------------------------------------------------------------------------
# Occupation linking (use case UC-79)
# ---------------------------------------------------------------------------


async def test_a_positive_verdict_links_the_occupation(
    db_session: AsyncSession,
) -> None:
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )

    await _service(db_session, _StubClassifier(_relevant())).classify_server(
        server, occupation=occupation
    )

    link = (
        await db_session.execute(
            select(ServerOccupation).where(ServerOccupation.server_id == server.id)
        )
    ).scalar_one()
    assert link.occupation_id == occupation.id
    assert link.assigned_by == "ai"


async def test_a_human_assignment_is_not_overwritten_by_a_later_model_pass(
    db_session: AsyncSession,
) -> None:
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )
    db_session.add(
        ServerOccupation(
            server_id=server.id,
            occupation_id=occupation.id,
            confidence=1.0,
            assigned_by="human",
        )
    )
    await db_session.flush()

    await _service(db_session, _StubClassifier(_relevant())).classify_server(
        server, occupation=occupation
    )

    link = (
        await db_session.execute(
            select(ServerOccupation).where(ServerOccupation.server_id == server.id)
        )
    ).scalar_one()
    assert link.assigned_by == "human"
    assert link.confidence == 1.0


async def test_a_negative_verdict_does_not_link_the_occupation(
    db_session: AsyncSession,
) -> None:
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )
    negative = ClassificationVerdict(
        relevance=Relevance.NOT_RELEVANT, score=5, confidence=0.9, model="stub-model"
    )

    await _service(db_session, _StubClassifier(negative)).classify_server(
        server, occupation=occupation
    )

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(ServerOccupation)
            .where(ServerOccupation.server_id == server.id)
        )
    ).scalar_one()
    assert count == 0


async def test_the_keyword_stage_links_when_no_model_looked(
    db_session: AsyncSession,
) -> None:
    """An installation with no API key still labels what it can defend.

    Every verdict there is a skip, so is_positive is false for all of them.
    Gating the link on a model that never runs meant the occupation column
    stayed empty on every row forever.
    """
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )

    outcome = await _service(db_session, NullClassifier("no API key")).classify_server(
        server, occupation=occupation
    )

    assert outcome.used_ai is False
    assert server.keyword_score >= 30

    link = (
        await db_session.execute(
            select(ServerOccupation).where(ServerOccupation.server_id == server.id)
        )
    ).scalar_one()
    assert link.occupation_id == occupation.id
    # Not passed off as a model's judgement, because no model made one.
    assert link.assigned_by == "keyword"
    assert link.confidence == pytest.approx(server.keyword_score / 100)


async def test_a_weak_keyword_score_links_nothing(
    db_session: AsyncSession,
) -> None:
    """Labelling a gaming server "Warehouse Worker" because a warehouse query
    happened to surface it is worse than leaving the column empty."""
    server, occupation = await _setup(
        db_session, name="Anime Club", description="Anime and manga fandom."
    )

    await _service(db_session, NullClassifier("no API key")).classify_server(
        server, occupation=occupation
    )

    assert server.keyword_score < 30
    count = (
        await db_session.execute(
            select(func.count())
            .select_from(ServerOccupation)
            .where(ServerOccupation.server_id == server.id)
        )
    ).scalar_one()
    assert count == 0


async def test_a_human_assignment_survives_a_keyword_pass(
    db_session: AsyncSession,
) -> None:
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )
    db_session.add(
        ServerOccupation(
            server_id=server.id,
            occupation_id=occupation.id,
            confidence=1.0,
            assigned_by="human",
        )
    )
    await db_session.flush()

    await _service(db_session, NullClassifier("no API key")).classify_server(
        server, occupation=occupation
    )

    link = (
        await db_session.execute(
            select(ServerOccupation).where(ServerOccupation.server_id == server.id)
        )
    ).scalar_one()
    assert link.assigned_by == "human"
    assert link.confidence == 1.0


async def test_geography_is_only_taken_from_a_positive_verdict(
    db_session: AsyncSession,
) -> None:
    """A model that judged a community irrelevant had no reason to reason
    carefully about where it is."""
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )
    negative = ClassificationVerdict(
        relevance=Relevance.NOT_RELEVANT,
        score=5,
        confidence=0.9,
        country="Narnia",
        language="Klingon",
        model="stub-model",
    )

    await _service(db_session, _StubClassifier(negative)).classify_server(
        server, occupation=occupation
    )

    # The model's answers are discarded. Deterministic detection may still fill
    # these fields from the text, which is a different and defensible source.
    assert server.country != "Narnia"
    assert server.language != "Klingon"


# ---------------------------------------------------------------------------
# Derived score (docs/CONVENTIONS.md section 7)
# ---------------------------------------------------------------------------


def test_without_an_ai_verdict_the_keyword_score_stands_alone() -> None:
    """An installation with no provider still ranks its results."""
    assert derive_relevance_score(keyword_score=75) == 75


def test_a_confident_verdict_moves_the_score_more_than_an_unconfident_one() -> None:
    confident = derive_relevance_score(
        keyword_score=40,
        ai_relevance_score=95,
        ai_confidence=0.95,
        ai_relevance=Relevance.RELEVANT,
    )
    unsure = derive_relevance_score(
        keyword_score=40,
        ai_relevance_score=95,
        ai_confidence=0.15,
        ai_relevance=Relevance.RELEVANT,
    )

    assert confident > unsure > 40


def test_a_negative_verdict_caps_the_score_but_keeps_the_record_visible() -> None:
    """The disagreement is preserved rather than resolved silently."""
    score = derive_relevance_score(
        keyword_score=95,
        ai_relevance_score=0,
        ai_confidence=0.9,
        ai_relevance=Relevance.NOT_RELEVANT,
    )

    assert score <= CONTRADICTED_CEILING
    assert score > 0


def test_an_abstention_caps_the_score_below_the_confident_matches() -> None:
    """The model saw the evidence and declined; that is not endorsement."""
    score = derive_relevance_score(
        keyword_score=95,
        ai_relevance_score=60,
        ai_confidence=0.3,
        ai_relevance=Relevance.INSUFFICIENT_EVIDENCE,
    )

    assert score <= ABSTAINED_CEILING


@pytest.mark.parametrize("keyword", [0, 50, 100])
def test_the_derived_score_is_bounded(keyword: int) -> None:
    score = derive_relevance_score(
        keyword_score=keyword,
        ai_relevance_score=100,
        ai_confidence=1.0,
        ai_relevance=Relevance.RELEVANT,
    )

    assert 0 <= score <= 100


async def test_the_whole_history_can_be_rescored_without_calling_anything(
    db_session: AsyncSession,
) -> None:
    """This is why the three inputs are kept rather than only the result."""
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )
    classifier = _StubClassifier(_relevant())
    service = _service(db_session, classifier)
    await service.classify_server(server, occupation=occupation)
    before = server.relevance_score
    calls_before = len(classifier.requests)

    updated = await service.rescore_all()

    assert updated >= 1
    assert server.relevance_score == before
    # Nothing was re-classified: the inputs were already stored.
    assert len(classifier.requests) == calls_before


async def test_detection_fills_language_when_the_ai_was_skipped(
    db_session: AsyncSession,
) -> None:
    """For a candidate below the gate this is the only chance the field has."""
    server, occupation = await _setup(
        db_session,
        name="Club de Anime",
        description=(
            "Comunidad para aficionados al anime y al manga. Hablamos de series "
            "y peliculas todos los dias."
        ),
    )

    outcome = await _service(db_session, _StubClassifier(_relevant())).classify_server(
        server, occupation=occupation
    )

    assert outcome.used_ai is False
    assert server.language == "Spanish"


async def test_detection_does_not_overwrite_the_models_answer(
    db_session: AsyncSession,
) -> None:
    server, occupation = await _setup(
        db_session,
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
    )

    await _service(db_session, _StubClassifier(_relevant())).classify_server(
        server, occupation=occupation
    )

    assert server.country == "United States"
    assert server.language == "English"


async def test_a_searched_country_alone_does_not_label_the_community(
    db_session: AsyncSession,
) -> None:
    """A discovery run targeting the United States must not report that every
    community it found is American."""
    server, occupation = await _setup(
        db_session,
        name="Anime Club",
        description="Anime and manga fandom community for fans of the genre.",
    )

    await _service(db_session, _StubClassifier(_relevant())).classify_server(
        server, occupation=occupation, target_country="United States"
    )

    assert server.country is None


# ---------------------------------------------------------------------------
# Content signals (docs/SOURCES.md)
# ---------------------------------------------------------------------------


async def test_a_source_declining_ai_input_is_still_discovered_and_scored(
    db_session: AsyncSession,
) -> None:
    """The community is kept and ranked; only the model is skipped.

    Keyword scoring is deterministic, so honouring the signal costs a finding
    nothing — which is the whole reason honouring it is affordable.
    """
    server, occupation = await _setup(
        db_session,
        name="Warehouse Workers United",
        description="A community for warehouse workers on the night shift.",
    )

    classifier = _RecordingClassifier()
    outcome = await ClassificationService(db_session, classifier).classify_server(
        server,
        occupation=occupation,
        page_title="Warehouse workers discord",
        page_snippet="A community for warehouse staff to talk about shifts and pay.",
        ai_input_permitted=_declines,
    )

    assert classifier.calls == 0, "content was sent to a classifier anyway"
    assert outcome.used_ai is False
    assert outcome.keyword.score > 0
    assert outcome.relevance_score > 0


async def test_the_reason_says_why_the_model_was_skipped(
    db_session: AsyncSession,
) -> None:
    """An operator seeing no AI score deserves to know it was a choice."""
    server, occupation = await _setup(
        db_session,
        name="Warehouse Workers United",
        description="A community for warehouse workers on the night shift.",
    )

    outcome = await ClassificationService(db_session, _RecordingClassifier()).classify_server(
        server,
        occupation=occupation,
        page_snippet="warehouse workers discord for night shift staff",
        ai_input_permitted=_declines,
    )

    assert "ai-input=no" in (outcome.verdict.skipped_reason or "")


async def test_the_gate_is_open_by_default(db_session: AsyncSession) -> None:
    """Absent is not a refusal; most of the web publishes no signal at all."""
    server, occupation = await _setup(
        db_session,
        name="Warehouse Workers United",
        description="A community for warehouse workers on the night shift.",
    )

    classifier = _RecordingClassifier()
    await ClassificationService(db_session, classifier).classify_server(
        server,
        occupation=occupation,
        page_title="warehouse workers discord",
        page_snippet="A community for warehouse staff discussing pay and shifts.",
    )

    assert classifier.calls == 1


class _RecordingClassifier:
    """Counts whether anything was actually sent to a model."""

    name = "recording"
    calls = 0

    async def classify(self, request: object) -> object:
        type(self).calls += 1
        from classification.ai.base import ClassificationVerdict

        return ClassificationVerdict.skipped("recorded")

    async def close(self) -> None:
        return None


async def _declines() -> bool:
    """A source that publishes Content-Signal: ai-input=no."""
    return False


async def test_permission_is_not_asked_for_when_the_model_would_not_run(
    db_session: AsyncSession,
) -> None:
    """Answering costs a robots.txt request; the answer only matters sometimes.

    Most candidates fall below the keyword gate and never reach the model, so
    asking their source's permission eagerly spent a request per classification
    to decide something that changed nothing.
    """
    server, occupation = await _setup(
        db_session,
        name="Minecraft Bedwars",
        description="A game server, nothing to do with warehouse work.",
    )

    asked = False

    async def permission() -> bool:
        nonlocal asked
        asked = True
        return True

    outcome = await ClassificationService(db_session, _RecordingClassifier()).classify_server(
        server, occupation=occupation, ai_input_permitted=permission
    )

    assert outcome.used_ai is False
    assert asked is False, "the source's permission was looked up needlessly"


async def test_permission_is_asked_for_when_the_model_would_run(
    db_session: AsyncSession,
) -> None:
    server, occupation = await _setup(
        db_session,
        name="Warehouse Workers United",
        description="A community for warehouse workers on the night shift.",
    )

    asked = False

    async def permission() -> bool:
        nonlocal asked
        asked = True
        return True

    await ClassificationService(db_session, _RecordingClassifier()).classify_server(
        server,
        occupation=occupation,
        page_title="warehouse workers discord",
        page_snippet="A community for warehouse staff discussing pay and shifts.",
        ai_input_permitted=permission,
    )

    assert asked is True

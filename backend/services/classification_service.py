"""Classifying a discovered community end to end.

Runs the three stages in order — keyword scoring, the AI gate, classification —
then records the result and updates the community's derived score
(use cases UC-21, UC-22, UC-58).

Every pass is appended to the classification history rather than replacing the
last one, so how a community's assessment changed over time is auditable
(use case UC-80).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger
from backend.models.classification import ClassificationResult
from backend.models.occupation import Keyword, Occupation
from backend.models.server import DiscordServer, ServerOccupation
from classification.ai.base import (
    AIClassifier,
    ClassificationRequest,
    ClassificationVerdict,
    Relevance,
)
from classification.ai.errors import ClassifierError
from classification.geography import infer_country
from classification.keyword_scorer import (
    KeywordScore,
    score_candidate,
    terms_from_keywords,
)
from classification.language import detect_language
from classification.scoring import derive_relevance_score

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ClassificationOutcome:
    """What one classification pass concluded."""

    keyword: KeywordScore
    verdict: ClassificationVerdict
    relevance_score: int
    #: Set when the AI stage was deliberately not run, and why.
    ai_skipped_reason: str | None = None

    @property
    def used_ai(self) -> bool:
        return self.verdict.was_classified


class ClassificationService:
    """Scores and classifies discovered communities."""

    def __init__(
        self,
        session: AsyncSession,
        classifier: AIClassifier,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.classifier = classifier
        self.settings = settings or get_settings()

    async def _occupation_terms(self, occupation: Occupation | None) -> dict[str, set[str]]:
        """Load the keyword buckets the scorer needs for one occupation."""
        if occupation is None:
            return {}

        rows = (
            await self.session.execute(
                select(Keyword.keyword, Keyword.keyword_type).where(
                    Keyword.occupation_id == occupation.id,
                    Keyword.active.is_(True),
                )
            )
        ).all()

        buckets = terms_from_keywords([(text, kind) for text, kind in rows])
        # The occupation's own name is an occupation term whether or not
        # someone remembered to add it as a keyword.
        buckets.setdefault("occupation", set()).add(occupation.name.lower())
        return buckets

    async def classify_server(
        self,
        server: DiscordServer,
        *,
        occupation: Occupation | None = None,
        query: str | None = None,
        page_title: str | None = None,
        page_snippet: str | None = None,
        context: str | None = None,
        target_country: str | None = None,
        ai_input_permitted: Callable[[], Awaitable[bool]] | None = None,
    ) -> ClassificationOutcome:
        """Score, classify, and record one community.

        The AI stage runs only when keyword evidence clears the configured gate.
        Below it the candidate is stored with its keyword score and no AI
        verdict — which is a fact worth keeping, not an absence: it says the
        pipeline looked and decided this was not worth paying to examine.

        ``ai_input_permitted`` answers whether the source this community was
        found on publishes ``Content-Signal: ai-input=no``. It is a callable
        rather than a value because answering costs a robots.txt lookup, and
        the answer only matters when the model would otherwise run — which is
        the minority of candidates, since most fall below the keyword gate.
        Asking eagerly meant a request per classification to decide something
        that was usually irrelevant.

        When the source declines, the community is still discovered, scored
        and ranked — keyword scoring is deterministic and needs no model — but
        its content is not sent to one.
        """
        buckets = await self._occupation_terms(occupation)

        keyword = score_candidate(
            server_name=server.name,
            description=server.description,
            page_title=page_title,
            page_snippet=page_snippet,
            context=context,
            query=query,
            occupation_terms=buckets.get("occupation"),
            related_terms=buckets.get("related"),
            company_terms=buckets.get("company"),
            geographic_terms=buckets.get("geographic"),
        )

        verdict = ClassificationVerdict.skipped("")
        skipped_reason: str | None = None

        if keyword.score < self.settings.ai_min_keyword_score:
            # Checked first: it is free, and it decides the majority of
            # candidates. Asking the source's permission before this would
            # spend a request to learn something that changes nothing.
            skipped_reason = (
                f"Keyword score {keyword.score} is below the "
                f"{self.settings.ai_min_keyword_score} threshold for AI classification"
            )
            verdict = ClassificationVerdict.skipped(skipped_reason)
        elif ai_input_permitted is not None and not await ai_input_permitted():
            # The source said its content may not be fed to a model. Honoured
            # even though the keyword score cleared the gate.
            skipped_reason = (
                "The source publishes Content-Signal: ai-input=no, so its "
                "content was not sent to a classifier"
            )
            verdict = ClassificationVerdict.skipped(skipped_reason)
        else:
            request = ClassificationRequest(
                server_name=server.name,
                description=server.description,
                source_title=page_title,
                source_snippet=page_snippet,
                context=context,
                query=query,
                target_occupation=occupation.name if occupation else None,
                target_country=target_country,
                member_count=server.member_count,
            )
            try:
                verdict = await self.classifier.classify(request)
            except ClassifierError as error:
                # A classifier failure must not lose the candidate. It keeps
                # its keyword score and is picked up by a later pass.
                skipped_reason = f"{type(error).__name__}: {error}"
                verdict = ClassificationVerdict.skipped(skipped_reason)
                logger.warning(
                    "Classification failed",
                    extra={
                        "server_id": server.id,
                        "error_type": type(error).__name__,
                    },
                )
            else:
                skipped_reason = verdict.skipped_reason

        relevance_score = derive_relevance_score(
            keyword_score=keyword.score,
            ai_relevance_score=verdict.score if verdict.was_classified else None,
            ai_confidence=verdict.confidence if verdict.was_classified else None,
            ai_relevance=verdict.relevance if verdict.was_classified else None,
        )

        outcome = ClassificationOutcome(
            keyword=keyword,
            verdict=verdict,
            relevance_score=relevance_score,
            ai_skipped_reason=skipped_reason,
        )
        await self._persist(
            server,
            outcome,
            occupation=occupation,
            page_title=page_title,
            context=context,
            target_country=target_country,
        )
        return outcome

    async def _persist(
        self,
        server: DiscordServer,
        outcome: ClassificationOutcome,
        *,
        occupation: Occupation | None,
        page_title: str | None = None,
        context: str | None = None,
        target_country: str | None = None,
    ) -> None:
        """Record the pass and update the community's current scores."""
        verdict = outcome.verdict

        self.session.add(
            ClassificationResult(
                server_id=server.id,
                keyword_score=outcome.keyword.score,
                ai_relevance_score=verdict.score if verdict.was_classified else None,
                ai_confidence=verdict.confidence if verdict.was_classified else None,
                relevance_score=outcome.relevance_score,
                model=verdict.model,
                ai_skipped_reason=outcome.ai_skipped_reason,
                reason=verdict.reason or outcome.keyword.explain(),
                industry=verdict.industry,
                country=verdict.country,
                language=verdict.language,
                classification_json=verdict.raw,
                prompt_tokens=verdict.prompt_tokens,
                completion_tokens=verdict.completion_tokens,
            )
        )

        server.keyword_score = outcome.keyword.score
        server.ai_relevance_score = verdict.score if verdict.was_classified else None
        server.ai_confidence = verdict.confidence if verdict.was_classified else None
        server.relevance_score = outcome.relevance_score

        if verdict.industry and not server.industry:
            server.industry = verdict.industry
        # Country and language are only taken from a positive verdict: a model
        # that judged a community irrelevant has no reason to have reasoned
        # carefully about where it is.
        if verdict.is_positive:
            if verdict.country and not server.country:
                server.country = verdict.country
                server.country_confidence = verdict.confidence
            if verdict.language and not server.language:
                server.language = verdict.language
                server.language_confidence = verdict.confidence

        # Deterministic detection fills what the model did not supply — for a
        # candidate below the AI gate, this is the only chance either field has
        # of being populated at all.
        if server.language is None:
            detected = detect_language(server.name, server.description, context)
            if detected.detected:
                server.language = detected.language
                server.language_confidence = detected.confidence

        if server.country is None:
            geography = infer_country(
                server.name,
                server.description,
                page_title,
                context,
                query_country=target_country,
            )
            if geography.inferred:
                server.country = geography.country
                server.country_confidence = geography.confidence

        # Who decided this community belongs to the occupation, and on what.
        #
        # A model saying "relevant" is the strongest evidence and keeps its own
        # confidence. But an installation with no API key never gets one: every
        # verdict is a skip, is_positive is false for all of them, and the link
        # could never be written at all. The keyword stage is the evidence that
        # actually ran there, so it is allowed to make the call once it clears
        # the same bar the system already uses to decide a community is worth a
        # model's attention. Below that bar nothing is linked — labelling a
        # gaming server "Warehouse Worker" because a warehouse query happened to
        # surface it would be worse than leaving the column empty.
        if occupation is not None:
            if verdict.is_positive:
                await self._link_occupation(
                    server, occupation, verdict.confidence, assigned_by="ai"
                )
            elif (
                not verdict.was_classified
                and outcome.keyword.score >= self.settings.ai_min_keyword_score
            ):
                await self._link_occupation(
                    server,
                    occupation,
                    # The 0-100 score read as a confidence, which is what it is.
                    outcome.keyword.score / 100,
                    assigned_by="keyword",
                )

        await self.session.flush()

        logger.info(
            "Classified community",
            extra={
                "server_id": server.id,
                "keyword_score": outcome.keyword.score,
                "ai_score": verdict.score if verdict.was_classified else None,
                "relevance_score": outcome.relevance_score,
                "used_ai": outcome.used_ai,
            },
        )

    async def _link_occupation(
        self,
        server: DiscordServer,
        occupation: Occupation,
        confidence: float,
        *,
        assigned_by: str,
    ) -> None:
        """Attach the community to the occupation it was found for.

        ``assigned_by`` records what decided it — the classifier or the keyword
        stage — so a later human correction stays distinguishable from either,
        and so a label written without a model looking is not passed off as one
        that had (use case UC-79).
        """
        existing = (
            (
                await self.session.execute(
                    select(ServerOccupation).where(
                        ServerOccupation.server_id == server.id,
                        ServerOccupation.occupation_id == occupation.id,
                    )
                )
            )
            .scalars()
            .first()
        )

        if existing is not None:
            # A human decision is never overwritten by a later model pass.
            if existing.assigned_by != "human":
                existing.confidence = confidence
                existing.assigned_by = assigned_by
            return

        self.session.add(
            ServerOccupation(
                server_id=server.id,
                occupation_id=occupation.id,
                confidence=confidence,
                assigned_by=assigned_by,
            )
        )

    async def rescore_all(self, *, batch_size: int = 500) -> int:
        """Recompute derived scores from stored inputs, without calling anything.

        This is why the three inputs are kept rather than only the result: when
        the formula changes, the entire history can be brought in line with it
        for the cost of a table scan instead of re-classifying everything.
        """
        updated = 0
        offset = 0

        while True:
            servers = (
                (
                    await self.session.execute(
                        select(DiscordServer)
                        .where(DiscordServer.merged_into_id.is_(None))
                        .order_by(DiscordServer.id)
                        .offset(offset)
                        .limit(batch_size)
                    )
                )
                .scalars()
                .all()
            )
            if not servers:
                break

            for server in servers:
                relevance = (
                    Relevance.RELEVANT
                    if server.ai_relevance_score is not None
                    and server.ai_relevance_score >= 50
                    else Relevance.NOT_RELEVANT
                    if server.ai_relevance_score is not None
                    else None
                )
                server.relevance_score = derive_relevance_score(
                    keyword_score=server.keyword_score,
                    ai_relevance_score=server.ai_relevance_score,
                    ai_confidence=server.ai_confidence,
                    ai_relevance=relevance,
                )
                updated += 1

            await self.session.flush()
            offset += batch_size

        logger.info("Re-scored communities", extra={"count": updated})
        return updated

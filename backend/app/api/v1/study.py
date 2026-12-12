"""Study lists, flashcard review and words to study after a session (ADR 032; FR-053, FR-090)."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.errors import error_responses
from app.schemas.study import (
    DrillAnswer,
    DrillOut,
    DrillOverrule,
    GrammarPoints,
    ReviewAnswer,
    ReviewCard,
    ReviewQueue,
    StudyItemCreate,
    StudyItemOut,
    StudyItems,
    StudyListCreate,
    StudyListOut,
    StudyListRename,
    StudyLists,
    StudySuggestionsOut,
)
from app.services import drills, study

router = APIRouter(prefix="/study", tags=["study"])
sessions_router = APIRouter(prefix="/sessions", tags=["study"])


@router.get("/lists", response_model=StudyLists, operation_id="listStudyLists")
async def get_lists(db: DbSession, user: CurrentUser) -> StudyLists:
    """The learner's lists with how many words are due and new. A first list, "My words", is made
    on first use."""
    return StudyLists(items=await study.lists(db, user))


@router.post(
    "/lists",
    response_model=StudyListOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="createStudyList",
    responses=error_responses(403, 409),
)
async def create_list(body: StudyListCreate, db: DbSession, user: CurrentUser) -> StudyListOut:
    """409 ``list_name_taken`` if a list of that kind already has the name."""
    return await study.create_list(db, user, body.name, body.kind)


@router.patch(
    "/lists/{list_id}",
    response_model=StudyListOut,
    operation_id="renameStudyList",
    responses=error_responses(403, 404, 409),
)
async def rename_list(
    list_id: uuid.UUID, body: StudyListRename, db: DbSession, user: CurrentUser
) -> StudyListOut:
    return await study.rename_list(db, user, list_id, body.name)


@router.delete(
    "/lists/{list_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteStudyList",
    responses=error_responses(403, 404),
)
async def delete_list(list_id: uuid.UUID, db: DbSession, user: CurrentUser) -> Response:
    """Deletes the list, its words and their review history."""
    await study.delete_list(db, user, list_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/lists/{list_id}/items",
    response_model=StudyItems,
    operation_id="listStudyItems",
    responses=error_responses(404),
)
async def get_items(list_id: uuid.UUID, db: DbSession, user: CurrentUser) -> StudyItems:
    return StudyItems(items=await study.items(db, user, list_id))


@router.post(
    "/items",
    response_model=StudyItemOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="addStudyItem",
    responses=error_responses(403, 404, 409),
)
async def add_item(request: Request, body: StudyItemCreate, db: DbSession, user: CurrentUser) -> StudyItemOut:
    """Saves one dictionary sense to a list, with the glosses the dictionary gives now and, if
    ``source_turn_id`` is one of the learner's turns, its sentence. 404 ``unknown_entry`` for an
    entry or sense the dictionary does not have; 409 ``already_in_list``."""
    return await study.add_item(
        db,
        user,
        request.app.state.providers.dictionary,
        list_id=body.list_id,
        entry_id=body.entry_id,
        sense_index=body.sense_index,
        source_turn_id=body.source_turn_id,
        note=body.note,
    )


@router.delete(
    "/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteStudyItem",
    responses=error_responses(403, 404),
)
async def delete_item(item_id: uuid.UUID, db: DbSession, user: CurrentUser) -> Response:
    await study.delete_item(db, user, item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/review",
    response_model=ReviewQueue,
    operation_id="getReviewQueue",
    responses=error_responses(404),
)
async def get_review(
    db: DbSession,
    user: CurrentUser,
    list_id: uuid.UUID | None = None,
    kind: Literal["vocabulary", "grammar"] = "vocabulary",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> ReviewQueue:
    """Items of one kind due now, from one list or all; each with the interval every rating would
    give. Words are reviewed as flashcards; grammar points with drills, then rated the same way."""
    return await study.review_queue(db, user, list_id=list_id, kind=kind, limit=limit)


@router.post(
    "/items/{item_id}/review",
    response_model=ReviewCard,
    operation_id="reviewStudyItem",
    responses=error_responses(403, 404),
)
async def review_item(item_id: uuid.UUID, body: ReviewAnswer, db: DbSession, user: CurrentUser) -> ReviewCard:
    """Records a rating and reschedules the card (FSRS). Repeating a ``client_review_id`` changes
    nothing."""
    return await study.answer(db, user, item_id, body.rating, body.client_review_id)


@sessions_router.get(
    "/{session_id}/study-suggestions",
    response_model=StudySuggestionsOut,
    operation_id="getStudySuggestions",
    responses=error_responses(404),
)
async def get_suggestions(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> StudySuggestionsOut:
    """Words the analysis model suggests studying after the session, checked against the session
    and the dictionary. ``state`` is ``none`` before the session has ended."""
    return await study.suggestions(db, user, session_id)


@sessions_router.post(
    "/{session_id}/study-suggestions",
    response_model=StudySuggestionsOut,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="requestStudySuggestions",
    responses=error_responses(403, 404, 409),
)
async def request_suggestions(
    request: Request, session_id: uuid.UUID, db: DbSession, user: CurrentUser
) -> StudySuggestionsOut:
    """Asks again (for example after a failure). 409 ``session_not_ended`` while it is going on."""
    return await study.ask_again(
        db, user, session_id, max_attempts=request.app.state.settings.job_max_attempts
    )


@router.get("/grammar-points", response_model=GrammarPoints, operation_id="listGrammarPoints")
async def grammar_points() -> GrammarPoints:
    """The curated grammar catalogue (FR-062): every point that can be saved and drilled."""
    return drills.catalog()


@router.post(
    "/items/{item_id}/drills",
    response_model=DrillOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="startDrill",
    responses=error_responses(403, 404, 409, 503),
)
async def start_drill(request: Request, item_id: uuid.UUID, db: DbSession, user: CurrentUser) -> DrillOut:
    """A new exercise for a saved grammar point, written by the analysis model and checked here
    (ADR 033). 409 ``not_grammar`` for a word; 503 ``drill_unavailable`` if none could be made."""
    return await drills.new_drill(db, user, request.app.state.providers.analysis, item_id)


@router.get(
    "/drills/{drill_id}",
    response_model=DrillOut,
    operation_id="getDrill",
    responses=error_responses(404),
)
async def get_drill(drill_id: uuid.UUID, db: DbSession, user: CurrentUser) -> DrillOut:
    return await drills.get_drill(db, user, drill_id)


@router.post(
    "/drills/{drill_id}/answer",
    response_model=DrillOut,
    operation_id="answerDrill",
    responses=error_responses(403, 404, 409, 503),
)
async def answer_drill(
    request: Request, drill_id: uuid.UUID, body: DrillAnswer, db: DbSession, user: CurrentUser
) -> DrillOut:
    """Checks an answer: right at once if it matches a model answer, else judged by the analysis
    model, which accepts valid alternatives. The same answer again returns the same result; a
    different one is 409 ``already_answered``."""
    return await drills.answer_drill(db, user, request.app.state.providers.analysis, drill_id, body.answer)


@router.put(
    "/drills/{drill_id}/overrule",
    response_model=DrillOut,
    operation_id="overruleDrill",
    responses=error_responses(403, 404, 409),
)
async def overrule_drill(
    drill_id: uuid.UUID, body: DrillOverrule, db: DbSession, user: CurrentUser
) -> DrillOut:
    """The learner's own call on their answer; the verdict is kept as it was. 409
    ``not_answered`` before an answer."""
    return await drills.overrule(db, user, drill_id, body.verdict)

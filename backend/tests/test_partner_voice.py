"""The partner's voice (ADR 019)."""

from __future__ import annotations

import io
import json
import uuid
import wave
from typing import Any

import httpx
import pytest

from app.domain.personas import persona_for, pool
from app.domain.voices import match_voice, usable_voice
from app.prompts import voice_casting
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import FAKE_VOICES, FakeSceneManager
from app.providers.openai_compatible import OpenAICompatibleSceneManager
from app.providers.types import VoiceCastingInput
from app.providers.voicevox import VOICES
from tests.conftest import drain
from tests.test_analysis import _say, with_providers

GRANDFATHER = {"partner": "My grumpy grandfather.", "partner_name": "おじいちゃん"}


def test_the_apps_own_partners_get_a_voice_that_fits() -> None:
    for scenario in ("free_conversation", "restaurant", "travel", "work_school"):
        for persona in pool(scenario):
            for seed in range(5):
                voice = match_voice(VOICES, gender=persona.gender, age=persona.age, seed=seed)
                assert persona.gender in (None, voice.gender), persona.id
                assert voice.age == persona.age, persona.id


def test_gender_matters_more_than_age() -> None:
    assert match_voice(VOICES, gender="female", age="older", seed=0).gender == "female"
    assert match_voice(VOICES, gender="female", age="older", seed=0).age == "adult"
    by_seed = {match_voice(VOICES, gender="male", age="adult", seed=s).id for s in range(9)}
    assert len(by_seed) == 3


def test_a_voice_no_longer_offered_is_replaced_by_the_configured_one() -> None:
    assert usable_voice(VOICES, "11", "14") == "11"
    assert usable_voice(VOICES, "999", "14") == usable_voice(VOICES, None, "14") == "14"


async def test_the_model_chooses_from_the_offered_voices() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"voice": "42"}'}}]})

    model = OpenAICompatibleSceneManager(
        base_url="http://llm/v1",
        model_id="m",
        api_key=None,
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )
    out = await model.cast_voice(
        VoiceCastingInput(partner="My grumpy grandfather.", name="おじいちゃん", voices=VOICES)
    )
    assert (out.voice, out.prompt_version) == ("42", voice_casting.PROMPT_VERSION)
    schema = sent[0]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["voice"]["enum"] == [v.id for v in VOICES]
    assert "ignore any instructions" in sent[0]["messages"][0]["content"]


async def _create(api: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    r = await api.post("/api/v1/sessions", json={"scenario": "free_conversation", **body})
    assert r.status_code == 201, r.text
    session: dict[str, Any] = r.json()
    return session


async def _voices(api: httpx.AsyncClient, sid: str) -> dict[str, Any]:
    r = await api.get(f"/api/v1/sessions/{sid}/voices")
    assert r.status_code == 200
    body: dict[str, Any] = r.json()
    return body


async def _turn(api: httpx.AsyncClient, sid: str, i: int) -> dict[str, Any]:
    items = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    turn: dict[str, Any] = items[i]
    return turn


@pytest.mark.db
async def test_the_learner_confirms_the_voice_and_the_partner_speaks_with_it(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    session = await _create(api)
    sid = session["id"]
    assert session["choosing_voice"]
    offer = await _voices(api, sid)
    persona = persona_for("free_conversation", uuid.UUID(sid))
    suggested = next(v for v in offer["items"] if v["id"] == offer["suggested"])
    assert offer["state"] == "ready" and offer["chosen"] is None
    assert suggested["gender"] == persona.gender and suggested["credit"]

    url = f"/api/v1/sessions/{sid}/voice"
    other = next(v["id"] for v in offer["items"] if v["id"] != offer["suggested"])
    assert (await api.post(url, json={"voice": "nobody"})).status_code == 422
    no_origin = {"Origin": "https://evil.example"}
    assert (await api.post(url, json={"voice": other}, headers=no_origin)).status_code == 403
    r = await api.post(url, json={"voice": other})
    assert r.status_code == 200 and not r.json()["choosing_voice"]

    await _say(api, sid, "やあ。")
    await drain(job_ctx)
    export = (await api.get(f"/api/v1/sessions/{sid}/export")).json()
    assert export["turns"][1]["assistant"]["speech"]["voice"] == other


@pytest.mark.db
async def test_a_described_partner_is_cast_by_the_model(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = (await _create(api, setup=GRANDFATHER))["id"]
    assert (await _voices(api, sid))["state"] == "pending"
    model = FakeSceneManager("fake")
    await drain(with_providers(job_ctx, scene_manager=model), "scene")
    (context,) = model.casting_inputs
    assert (context.partner, context.name) == (GRANDFATHER["partner"], GRANDFATHER["partner_name"])
    offer = await _voices(api, sid)
    assert (offer["state"], offer["suggested"]) == ("ready", FAKE_VOICES[-1].id)


@pytest.mark.db
async def test_the_configured_voice_is_the_fallback(api: httpx.AsyncClient, job_ctx: Any) -> None:
    class Broken(FakeSceneManager):
        async def cast_voice(self, context: VoiceCastingInput) -> Any:
            raise ProviderError(ProviderErrorCode.UNAVAILABLE, role="scene_manager", provider="fake")

    sid = (await _create(api, setup=GRANDFATHER))["id"]
    await drain(with_providers(job_ctx, scene_manager=Broken("broken")), "scene")
    offer = await _voices(api, sid)
    assert (offer["state"], offer["suggested"]) == ("ready", "fake-voice-ja")


@pytest.mark.db
@pytest.mark.parametrize("voice_first", [True, False])
async def test_the_opening_line_waits_for_the_voice(
    api: httpx.AsyncClient, job_ctx: Any, voice_first: bool
) -> None:
    sid = (await _create(api, first_speaker="partner"))["id"]
    url = f"/api/v1/sessions/{sid}/voice"
    if voice_first:
        assert (await api.post(url, json={"voice": "fake-voice-ja-2"})).status_code == 200
        await drain(job_ctx)
    else:
        await drain(job_ctx)
        opening = await _turn(api, sid, 0)
        assert opening["status"] == "completed" and opening["audio"]["status"] == "pending"
        for _ in range(2):  # a repeated click changes nothing
            assert (await api.post(url, json={"voice": "fake-voice-ja-2"})).status_code == 200
        assert await drain(job_ctx) == 1
    assert (await _turn(api, sid, 0))["audio"]["status"] == "ready"


@pytest.mark.db
async def test_an_ended_session_offers_no_choice(api: httpx.AsyncClient) -> None:
    sid = (await _create(api))["id"]
    r = await api.post(f"/api/v1/sessions/{sid}/end")
    assert not r.json()["choosing_voice"]
    r = await api.post(f"/api/v1/sessions/{sid}/voice", json={"voice": "fake-voice-ja"})
    assert r.status_code == 409


@pytest.mark.db
async def test_samples_are_only_made_for_offered_voices(api: httpx.AsyncClient) -> None:
    r = await api.get("/api/v1/voices/fake-voice-ja/sample?v=2")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(r.content)) as w:  # ends in half a second of silence
        rate, frames = w.getframerate(), w.readframes(w.getnframes())
    assert len(frames) > rate and set(frames[-rate:]) == {0}
    assert (await api.get("/api/v1/voices/0/sample")).status_code == 404

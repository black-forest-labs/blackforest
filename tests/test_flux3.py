"""FLUX 3 Image and FLUX 3 Image Klein: catalog, request bodies, and a full job.

The request shapes mirror ``Flux3ImageInputs`` and ``Flux3ImageKleinInputs`` in
the live OpenAPI spec (https://api.bfl.ai/openapi.json): reference images go in
one ``images`` list (not ``input_image*`` slots), and unknown fields are a 422.
"""

from __future__ import annotations

import pytest

from bfl import _catalog
from bfl._client import AsyncBFL
from bfl._exceptions import BFLValidationError
from bfl._requests import build_payload
from tests.test_hardening import FakeAsyncTransport

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def test_catalog_has_flux3_models():
    image = _catalog.resolve("flux-3-image")
    klein = _catalog.resolve("flux-3-image-klein")
    assert image.path == "/v1/flux-3-image"
    assert klein.path == "/v1/flux-3-image-klein"
    assert image.family == klein.family == "flux3"
    assert image.max_reference_images == klein.max_reference_images == 10
    assert _catalog.resolve("flux3-image") is image
    assert _catalog.resolve("flux3-image-klein") is klein


def test_flux3_image_minimal_payload():
    spec = _catalog.resolve("flux-3-image")
    payload = build_payload(spec, {"prompt": "a fox", "aspect_ratio": "16:9"})
    assert payload == {"prompt": "a fox", "aspect_ratio": "16:9"}


def test_flux3_image_all_fields():
    spec = _catalog.resolve("flux-3-image")
    payload = build_payload(
        spec,
        {
            "prompt": "a fox",
            "resolution": "2k",
            "safety_tolerance": 3,
            "grounding": False,
            "user": "end-user-42",
        },
    )
    assert payload == {
        "prompt": "a fox",
        "resolution": "2k",
        "safety_tolerance": 3,
        "grounding": False,
        "user": "end-user-42",
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"seed": 7},  # FLUX 3 Image has no seed
        {"input_image": "https://example.com/a.png"},  # slots are FLUX.2 only
        {"webhook_url": "https://example.com/hook"},  # not in Flux3ImageInputs
        {"output_format": "png"},
        {"aspect_ratio": "17:9"},
        {"resolution": "8k"},
        {"width": 1024},  # width without height
        {"width": 255, "height": 1024},  # below the 256 floor
    ],
)
def test_flux3_image_rejects_what_the_api_rejects(bad):
    spec = _catalog.resolve("flux-3-image")
    with pytest.raises(BFLValidationError):
        build_payload(spec, {"prompt": "x", **bad})


def test_flux3_pixel_cap_is_lower_with_references():
    spec = _catalog.resolve("flux-3-image")
    big = {"prompt": "x", "width": 4096, "height": 4096}  # 16.7 MP
    assert build_payload(spec, big)["width"] == 4096
    with pytest.raises(BFLValidationError):
        build_payload(spec, {**big, "images": ["https://example.com/a.png"]})


def test_flux3_klein_payload_and_its_own_fields():
    spec = _catalog.resolve("flux-3-image-klein")
    payload = build_payload(
        spec,
        {
            "prompt": "x",
            "seed": 7,
            "steps": 8,
            "output_format": "png",
            "width": 64,
            "height": 64,
        },
    )
    assert payload == {
        "prompt": "x",
        "seed": 7,
        "steps": 8,
        "output_format": "png",
        "width": 64,
        "height": 64,
    }
    for bad in ({"grounding": True}, {"steps": 17}, {"output_format": "webp"}):
        with pytest.raises(BFLValidationError):
            build_payload(spec, {"prompt": "x", **bad})


def test_flux3_images_go_in_one_list_and_are_encoded(client, fake_transport):
    fake_transport.queue(
        {"id": "t1", "polling_url": "https://api.bfl.ai/v1/get_result?id=t1"}
    )
    client.flux3.image.submit(
        "Turn image 1 into the style of image 2",
        images=["https://example.com/a.png", PNG],
    )
    call = fake_transport.calls[0]
    assert call["url"] == "/v1/flux-3-image"
    body = call["json"]
    assert "input_image" not in body
    assert body["images"][0] == "https://example.com/a.png"
    assert body["images"][1] != PNG and isinstance(body["images"][1], str)  # base64


def test_flux3_reference_limit_is_ten(client):
    with pytest.raises(BFLValidationError):
        client.flux3.image.submit("x", images=["https://example.com/a.png"] * 11)


def test_flux3_image_generate_polls_reasoning_to_ready(client, fake_transport):
    """The full FLUX 3 lifecycle through the typed namespace (needs #11)."""
    poll = "https://api.bfl.ai/v1/get_result?id=t1"
    fake_transport.queue(
        {"id": "t1", "polling_url": poll, "cost": 10.0},
        {"id": "t1", "status": "Pending"},
        {"id": "t1", "status": "Reasoning"},
        {"id": "t1", "status": "Generating"},
        {
            "id": "t1",
            "status": "Ready",
            "result": {
                "sample": "https://cdn/x.jpg",
                "prompt": "expanded",
                "duration": 9.1,
            },
        },
    )
    result = client.flux3.image.generate("a fox", poll_interval=0.0)
    assert result.url == "https://cdn/x.jpg"
    assert result.seed is None
    assert fake_transport.calls[0]["json"] == {"prompt": "a fox"}


def test_flux3_klein_via_flat_model_selection(client, fake_transport):
    fake_transport.queue(
        {"id": "t2", "polling_url": "https://api.bfl.ai/v1/get_result?id=t2"}
    )
    client.submit("a fox", model="flux-3-image-klein", seed=3)
    assert fake_transport.calls[0]["url"] == "/v1/flux-3-image-klein"
    assert fake_transport.calls[0]["json"] == {"prompt": "a fox", "seed": 3}


@pytest.mark.asyncio
async def test_flux3_async_namespace():
    c = AsyncBFL(api_key="bfl_" + "x" * 32)
    c._transport = FakeAsyncTransport(
        [
            {"id": "t3", "polling_url": "https://api.bfl.ai/v1/get_result?id=t3"},
            {"id": "t3", "status": "Reasoning"},
            {"id": "t3", "status": "Ready", "result": {"sample": "https://cdn/y.jpg"}},
        ]
    )
    c._build_namespaces()
    result = await c.flux3.image_klein.generate("a fox", poll_interval=0.0)
    assert result.url == "https://cdn/y.jpg"
    assert c._transport.calls[0]["url"] == "/v1/flux-3-image-klein"
    await c.aclose()


def test_flux3_single_string_reference_is_one_image():
    payload = build_payload(
        _catalog.resolve("flux-3-image"),
        {"prompt": "p", "images": "https://e.com/a.png"},
    )
    assert payload["images"] == ["https://e.com/a.png"]


def test_flux3_image_accepts_version_latest_only():
    assert (
        build_payload(
            _catalog.resolve("flux-3-image"), {"prompt": "p", "version": "latest"}
        )["version"]
        == "latest"
    )
    with pytest.raises(BFLValidationError):
        build_payload(
            _catalog.resolve("flux-3-image"), {"prompt": "p", "version": "v2"}
        )
    with pytest.raises(BFLValidationError):
        build_payload(
            _catalog.resolve("flux-3-image-klein"), {"prompt": "p", "version": "latest"}
        )


def test_flux3_user_rejects_nul_byte():
    with pytest.raises(BFLValidationError):
        build_payload(
            _catalog.resolve("flux-3-image"), {"prompt": "p", "user": "a\x00b"}
        )

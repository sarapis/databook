"""The pdf-ocr job image (api/Dockerfile.pdfocr). Owner, 2026-10-29: pdf-ocr is BUILT HERE
from a pinned commit of its source, never taken from its author's prebuilt release, and runs
in its own image the way typed-sign runs Typed Standards. Every input is pinned."""
import os
import re

import yaml

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(API)
DOCKERFILE = open(os.path.join(API, "Dockerfile.pdfocr"), encoding="utf-8").read()


def _arg(name):
    m = re.search(rf"^ARG {name}=(\S+)$", DOCKERFILE, re.M)
    assert m, f"{name} is not pinned in Dockerfile.pdfocr"
    return m.group(1)


def test_pdf_ocr_is_built_from_one_exact_commit_of_its_source():
    assert re.fullmatch(r"[0-9a-f]{40}", _arg("PDF_OCR_COMMIT")), "a full commit id, never a branch or tag"
    assert _arg("PDF_OCR_REPO") == "https://github.com/Symbiosis-Lab/moss-registry"
    assert 'test "$(git rev-parse HEAD)" = "$PDF_OCR_COMMIT"' in DOCKERFILE, "the build proves what it checked out"
    assert "cargo build --release --locked" in DOCKERFILE, "crates exactly as Cargo.lock pins them"
    assert "PDF_OCR_COMMIT=$PDF_OCR_COMMIT" in DOCKERFILE, "the job records which commit read each PDF"


def test_no_prebuilt_pdf_ocr_is_ever_downloaded():
    assert "Symbiosis-Lab/moss-registry/releases" not in DOCKERFILE
    assert not re.search(r"pdf-ocr-[\d.]+.*\.(zip|tar\.gz)", DOCKERFILE)


def test_every_downloaded_file_is_checked_against_its_sha256():
    for name in ("PDFIUM_SHA256_AMD64", "PDFIUM_SHA256_ARM64", "TESSDATA_SHA256"):
        assert re.fullmatch(r"[0-9a-f]{64}", _arg(name)), name
    assert _arg("PDFIUM_RELEASE") == "chromium/8086"
    assert DOCKERFILE.count("sha256sum -c -") == 2, "pdfium and the language data, each checked"
    assert re.search(r"tessdata_fast/[0-9a-f]{40}/eng\.traineddata", _arg("TESSDATA_URL")), "a commit, not a branch"


def test_base_images_are_pinned_to_versions():
    assert "FROM rust:1.90.0-slim-bookworm AS build" in DOCKERFILE
    assert "COPY --from=ghcr.io/astral-sh/uv:0.12.19" in DOCKERFILE, "the same uv as the api image"


def test_the_job_is_a_profiled_one_off_never_started_by_up_and_calls_no_model():
    compose = yaml.safe_load(open(os.path.join(ROOT, "docker-compose.yml"), encoding="utf-8"))
    svc = compose["services"]["pdf-ocr"]
    assert svc["profiles"] == ["jobs"] and svc["build"]["dockerfile"] == "Dockerfile.pdfocr"
    assert "ports" not in svc and "restart" not in svc
    env = svc["environment"]
    assert "GEMINI_API_KEY" not in env, "it reads text; it never calls a model"
    assert {"RAW_ARCHIVE_S3_URI", "POSTGRES_PASSWORD_FILE"} <= set(env)
    for name, other in compose["services"].items():
        assert "pdf-ocr" not in (other.get("depends_on") or {}), name


def test_the_api_image_carries_no_ocr_stack():
    api = open(os.path.join(API, "Dockerfile"), encoding="utf-8").read()
    assert "tesseract" not in api and "pdf-ocr" not in api and "pdfium" not in api

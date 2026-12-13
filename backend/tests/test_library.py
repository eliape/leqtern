import pytest
from fastapi.testclient import TestClient
from pdfs import filler, make_pdf

from leqtern import main
from leqtern.library import Library, garbled, page_name

LABELS = "<< /Nums [0 << /S /r >> 2 << /S /D /St 1 >>] >>"


@pytest.fixture
def library(tmp_path):
    return Library(tmp_path)


async def test_reads_text_labels_and_bookmarks(library) -> None:
    data = make_pdf(
        [filler("limits"), [], filler("the chain rule")],
        labels=LABELS,
        bookmarks=[("1 Limits", 1), ("2 Derivatives", 3)],
    )
    doc = await library.add(data, "calc.pdf")
    assert doc.page_count == 3
    assert [p.label for p in doc.pages] == ["i", "ii", "1"]
    assert [p.scanned for p in doc.pages] == [False, True, False]
    assert "chain rule" in doc.pages[2].text
    assert [(b.title, b.page) for b in doc.bookmarks] == [("1 Limits", 1), ("2 Derivatives", 3)]
    assert page_name(doc, 3) == 'p. 3 (printed "1")'


async def test_stores_each_pdf_once_and_reloads_it(library, tmp_path) -> None:
    data = make_pdf([filler("limits")])
    first = await library.add(data, "a.pdf")
    again = await library.add(data, "a.pdf")
    assert first.id == again.id
    assert len(list((tmp_path / "docs").iterdir())) == 1
    assert Library(tmp_path).get(first.id).pages[0].text == first.pages[0].text


async def test_renders_pages_as_jpeg(library) -> None:
    doc = await library.add(make_pdf([[], filler("x")]), "a.pdf")
    image = await library.render(doc.id, 1, 400)
    assert image[:3] == b"\xff\xd8\xff"


async def test_finds_pictures_and_drawings(library) -> None:
    # Page 2 has a picture (an image object, which once crashed the lookup), page 3 a line
    # drawing, page 1 only text.
    pages = [filler(f"circuits {n}") for n in range(1, 4)]
    doc = await library.add(make_pdf(pages, drawn={3}, pictured={2}), "circuits.pdf")
    assert await library.drawings(doc.id, [1, 2, 3]) == {2, 3}


def test_garbled_text_is_mostly_unreadable_characters() -> None:
    assert garbled("��� ab")
    assert not garbled("An ordinary sentence.")


def test_pasted_images_are_kept_and_served():
    client = TestClient(main.app)
    png = b"\x89PNG\r\n\x1a\nfake"
    saved = client.post("/api/images", content=png, headers={"content-type": "image/png"})
    assert saved.status_code == 200
    image_id = saved.json()["id"]
    assert image_id.endswith(".png")
    served = client.get(f"/api/images/{image_id}")
    assert served.content == png
    assert served.headers["content-type"] == "image/png"
    assert client.get("/api/images/..%2Fworkspace.json").status_code == 404
    assert served.headers["x-content-type-options"] == "nosniff"
    refused = client.post("/api/images", content=b"x", headers={"content-type": "text/plain"})
    assert refused.status_code == 415
    not_image = client.post("/api/images", content=b"<html>", headers={"content-type": "image/png"})
    assert not_image.status_code == 415

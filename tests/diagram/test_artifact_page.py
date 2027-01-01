# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The interactive page of the worked example is one standalone HTML document: complete head, plain
<a download> links with data URIs, inline scripts only, no host-specific save interface (check_artifact.py)."""
from types import SimpleNamespace

import check_artifact as A


def palettes(case):
    return len([p for p in case.glob("final-*.svg") if ".static" not in p.name])


def test_toy_page_passes(toy_build):
    import build
    page = toy_build / "toy-case.html"
    assert palettes(toy_build) >= 2
    # the zipped .drawio files carry the build's SOURCE_DATE_EPOCH (the newest source mtime)
    assert A.check(page, epoch=build.source_epoch(toy_build), palettes=palettes(toy_build)) == []


def test_page_title_and_head(toy_build):
    head = (toy_build / "toy-case.html").read_text(encoding="utf-8")[:2000]
    assert head.startswith("<!doctype html>")
    assert "<title>Fictional enzyme X deficiency: mechanism</title>" in head


def mutated(toy_copy, old, new):
    page = toy_copy / "toy-case.html"
    text = page.read_text(encoding="utf-8")
    assert old in text
    page.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")
    return A.check(page, palettes=palettes(toy_copy))


def test_a_fragment_fails(toy_copy):
    bad = mutated(toy_copy, "<!doctype html>", "")
    assert any("doctype" in b for b in bad)


def test_an_external_script_fails(toy_copy):
    bad = mutated(toy_copy, "</body>", '<script src="https://example.org/x.js"></script></body>')
    assert any("external script" in b for b in bad)


def test_a_host_save_interface_fails(toy_copy):
    bad = mutated(toy_copy, "</body>", "<script>window.claude && 1;</script></body>")
    assert any("host-specific" in b for b in bad)


def test_a_download_without_the_attribute_fails(toy_copy):
    bad = mutated(toy_copy, ' download="toy-case-drawio.zip"', "")
    assert any("plain <a download>" in b for b in bad)


def test_figure_data_carries_arrow_labels_and_flags():
    import make_artifact
    nodes = {k: dict(role="mech", text=k, bold=False, cluster="s", attrs=at)
             for k, at in (("gene", {}), ("low", {"flags": ("pitfall", "urgent")}))}
    content = SimpleNamespace(NODES=nodes, CLUSTERS={"s": "S"}, EDGES=[
        dict(a="gene", b="low", kind="stim", label="Ca2+\u00a0ions"), dict(a="low", b="gene", kind="inh", label=None)])
    case = SimpleNamespace(content=content, artifact=None, meta={}, role_name={})
    parts = dict(viewbox=[0, 0, 9, 9], stages={},
                 nodes={k: dict(role="mech", stage="s", rect=(0, 0, 1, 1)) for k in nodes},
                 edges=[dict(a="gene", b="low", k="stim"), dict(a="low", b="gene", k="inh")])
    data = make_artifact.fig_data(case, parts, "k")
    assert [e.get("label") for e in data["edges"]] == ["Ca2+ ions", None]
    assert data["nodes"]["low"]["f"] == ["Urgent", "Pitfall"] and "f" not in data["nodes"]["gene"]

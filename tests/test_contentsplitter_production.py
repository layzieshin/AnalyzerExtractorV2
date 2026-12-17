import pytest

from src.contentsplitter.api import split_by_assay_name_and_key
from src.contentsplitter.api import split_assay_sections
from src.contentsplitter.contentsplitter import ContentSplitError
from src.contentsplitter.model import AssayDescriptor


def test_split_by_assay_name_and_key_happy_path():
    text = "Header\nAssay A\n(1111)\nblock-a\nAssay B\n(2222)\nblock-b"
    assays = [
        AssayDescriptor(assay_key="(1111)", assay_name="Assay A"),
        AssayDescriptor(assay_key="(2222)", assay_name="Assay B"),
    ]
    blocks = split_by_assay_name_and_key(text, assays)
    assert "block-a" in blocks["(1111)"]
    assert "block-b" in blocks["(2222)"]


def test_split_by_assay_name_and_key_requires_key_after_name():
    text = "Assay A\nblock-a\n(1111)"
    assays = [AssayDescriptor(assay_key="(2222)", assay_name="Assay A")]
    with pytest.raises(ContentSplitError):
        split_by_assay_name_and_key(text, assays)


def test_anchored_sections_keep_manufacturer_block_units_and_exact_offsets():
    text = "\n".join(["Earlier reference to Instrument Alpha", "Instrument Alpha", "Plate: P1", "Lot: L1",
                      r"Test: C:\Assays\Instrument Alpha.asy (1C9E)", "Referenzwerte (U/mL)", "Einheit (IU)",
                      "Value: 106.4", "Unknown assay (FADE)", "Value: 999"])
    sections = split_assay_sections(text)
    assert [row.assay_key for row in sections] == ["(1c9e)", "(fade)"]
    target = sections[0]
    assert target.raw_assay_key == "(1C9E)" and target.assay_name == "Instrument Alpha"
    assert target.text.startswith("Instrument Alpha\nPlate: P1\nLot: L1\nTest:")
    assert "Value: 106.4" in target.text and "Value: 999" not in target.text
    assert "Referenzwerte (U/mL)" in target.text and "Einheit (IU)" in target.text
    for section in sections:
        assert text[section.start:section.end] == section.text


@pytest.mark.parametrize("text", ["Assay A (1111)\nValue: 1\nAssay A (1111)\nValue: 2",
                                 "Instrument Alpha (1111)\nTest: C:\\Assays\\Instrument Alpha.asy (2222)"])
def test_anchored_sections_reject_duplicate_or_conflicting_identity(text):
    with pytest.raises(ContentSplitError, match="assay_header_ambiguous"):
        split_assay_sections(text)


def test_anchored_sections_accept_special_keys_only_from_explicit_configuration():
    text = "Custom assay (custom-key)\nValue: 7\nUnknown assay (FADE)\nValue: 99"
    assert [row.assay_key for row in split_assay_sections(text)] == ["(fade)"]
    result = split_assay_sections(text, known_keys=("(custom-key)",))
    assert [row.assay_key for row in result] == ["(custom-key)", "(fade)"]
    assert "Value: 99" not in result[0].text


def _report_head(name="Assay A", key="1111", plate="P1", time="12:30:00", date="01.01.2026",
                 status="erfüllt"):
    return [f"{name} Validationskriterien {status}",
            f"Plattenname: {plate} Zeit: {time} O.D. Obergrenze: 3,500",
            f"Anwender: Operator Datum: {date} Wellenlängen: 450nm/620nm",
            rf"Test: C:\Assays\{name}.asy ({key})"]


def test_repeated_report_header_keeps_exact_legacy_block_and_next_assay_boundary():
    from src.contentsplitter.api import AssayDescriptor
    a = _report_head()
    b = _report_head("Assay B", "2222")
    pages = [a + ["A1", "Assay A", "graph"], a + ["A2"], b + ["B1"]]
    text = "\n".join(line for page in pages for line in page)
    sections = split_assay_sections(text, page_starts=(0, 7, 12))
    old = split_by_assay_name_and_key(text, [AssayDescriptor("(1111)", "Assay A"),
                                               AssayDescriptor("(2222)", "Assay B")])
    assert [s.assay_key for s in sections] == ["(1111)", "(2222)"]
    for s in sections:
        assert s.text == text[s.start:s.end] == old[s.assay_key]
    assert "A2" in sections[0].text and "B1" not in sections[0].text


def test_status_beside_title_preserves_header_even_without_page_metadata():
    text = "\n".join(_report_head() + ["Value: 5"])
    assert split_assay_sections(text)[0].text == text


def _wrapped_head(name="Anti-Chlamydia pneumoniae IgA", key="238a", **kwargs):
    head = _report_head(name=name, key=key, **kwargs)
    prefix, suffix = name.rsplit(" ", 1)
    return [head[0].replace(name, prefix), suffix, *head[1:]]


def test_wrapped_title_preserves_complete_measurement_and_original_offsets():
    a = _wrapped_head() + ["Value: 123", "Anti-Chlamydia trachomatis IgG", "graph"]
    b = _wrapped_head("Anti-Chlamydia trachomatis IgG", "0767", plate="P2") + ["Value: 456"]
    c = _report_head("Third assay", "fade") + ["Value: 789"]
    text = "\n".join(a + b + c)
    sections = split_assay_sections(text, page_starts=(0, len(a)))
    assert [s.assay_key for s in sections] == ["(238a)", "(0767)", "(fade)"]
    for section, rows in zip(sections, (a, b, c)):
        assert section.text == text[section.start:section.end] == "\n".join(rows)
    assert sections[0].start == 0
    assert sections[0].assay_name == "Anti-Chlamydia pneumoniae IgA"


@pytest.mark.parametrize("title", [
    ["Anti-Chlamydia pneumoniae", "IgA"],
    ["Anti-Chlamydia pneumoniae", "IgA Validationskriterien nicht erfüllt"],
    ["Anti-Chlamydia Validationskriterien erfüllt", "pneumoniae IgA"],
])
def test_wrapped_title_needs_no_assay_specific_exception(title):
    text = "\n".join(title + _wrapped_head()[2:])
    assert split_assay_sections(text)[0].text == text


@pytest.mark.parametrize("title", [
    ["Anti-Chlamydia pneumoniae Validationskriterien erfüllt", "IgG"],
    ["Anti-Chlamydia trachomatis", "IgA"],
    ["Anti-Chlamydia pneumoniae Validationskriterien erfüllt", "IgA Validationskriterien nicht erfüllt"],
    ["Anti-Chlamydia pneumoniae", "IgA result"],
])
def test_inexact_wrapped_title_never_imports_unconfirmed_metadata(title):
    rows = title + _wrapped_head()[2:]
    assert split_assay_sections("\n".join(rows))[0].text == rows[-1]


@pytest.mark.parametrize("index", [2, 3])
def test_wrapped_title_alone_cannot_replace_missing_measurement_metadata(index):
    rows = _wrapped_head()
    rows[index] = "graph"
    assert split_assay_sections("\n".join(rows))[0].text == rows[-1]


@pytest.mark.parametrize("prefix", [["Anti-Chlamydia pneumoniae IgA (238a)"],
                                    ["Anti-Chlamydia pneumoniae IgA", "(238a)"]])
def test_wrapped_title_retains_adjacent_matching_anchors(prefix):
    text = "\n".join(prefix + _wrapped_head())
    assert split_assay_sections(text)[0].text == text


def test_wrapped_title_does_not_override_conflicting_id_or_orphaned_header():
    for prefix in (["Anti-Chlamydia pneumoniae IgA (0767)"], _wrapped_head(plate="P2")[:-1]):
        with pytest.raises(ContentSplitError, match="assay_header_ambiguous"):
            split_assay_sections("\n".join(prefix + _wrapped_head()))


def test_wrapped_continuation_keeps_exact_measurement_and_next_boundary():
    first = _wrapped_head() + ["A1"]
    second = _wrapped_head() + ["A2"]
    other = _report_head("Assay B", "fade") + ["B1"]
    text = "\n".join(first + second + other)
    a, b = split_assay_sections(text, page_starts=(0, len(first), len(first + second)))
    assert a.text == text[a.start:a.end] == "\n".join(first + second)
    assert b.text == text[b.start:b.end] == "\n".join(other)


@pytest.mark.parametrize("changed", [{"plate": "P2"}, {"status": "nicht erfüllt"}, {"time": "12:30:01"}])
def test_wrapped_continuation_must_have_identical_measurement(changed):
    first = _wrapped_head() + ["A1"]
    with pytest.raises(ContentSplitError, match="assay_header_ambiguous"):
        split_assay_sections("\n".join(first + _wrapped_head(**changed)), page_starts=(0, len(first)))


@pytest.mark.parametrize("starts", [(), (0,), (0, 1, 6), (0, 6, 8)])
def test_wrapped_continuation_requires_intact_physical_page_headers(starts):
    text = "\n".join(_wrapped_head() + ["A1"] + _wrapped_head())
    with pytest.raises(ContentSplitError, match="assay_header_ambiguous"):
        split_assay_sections(text, page_starts=starts)


@pytest.mark.parametrize("title", [["Assay A (1111)"], ["Assay A", "(1111)"]])
def test_matching_adjacent_keyed_title_remains_the_start(title):
    head = _report_head()
    head[0] = "Assay A"
    text = "\n".join(title + head)
    assert split_assay_sections(text, page_starts=(0,))[0].text == text


@pytest.mark.parametrize("starts", [(0, 5, 6), (0, 2, 5)])
def test_header_spanning_physical_pages_cannot_prove_continuation(starts):
    text = "\n".join(_report_head() + ["A1"] + _report_head())
    with pytest.raises(ContentSplitError, match="assay_header_ambiguous"):
        split_assay_sections(text, page_starts=starts)


@pytest.mark.parametrize("change", [{"plate": "P2"}, {"time": "12:31:00"}, {"date": "02.01.2026"},
                                     {"name": "Assay B"}, {"status": "nicht erfüllt"}])
def test_same_key_different_report_is_not_a_continuation(change):
    text = "\n".join(_report_head() + ["A1"] + _report_head(**change) + ["Different"])
    with pytest.raises(ContentSplitError, match="assay_header_ambiguous"):
        split_assay_sections(text, page_starts=(0, 5))


@pytest.mark.parametrize("starts", [(), (0,), (0, 4)])
def test_repetition_without_physical_page_start_is_ambiguous(starts):
    text = "\n".join(_report_head() + ["A1"] + _report_head() + ["A2"])
    with pytest.raises(ContentSplitError, match="assay_header_ambiguous"):
        split_assay_sections(text, page_starts=starts)


def test_known_unknown_known_cannot_be_merged_across_foreign_report():
    rows = _report_head() + _report_head("Assay B", "fade") + _report_head()
    with pytest.raises(ContentSplitError, match="assay_header_ambiguous"):
        split_assay_sections("\n".join(rows), known_keys=("(1111)",), page_starts=(0, 4, 8))


def test_unconfirmed_measurement_title_is_not_a_chart_caption_of_another_assay():
    orphan = _report_head(plate="P1")[:3]
    orphan[0] = "Assay A"
    second = _report_head(plate="P2")
    rows = ["Assay B (2222)", "B result"] + orphan + ["Wrong value"] + second
    with pytest.raises(ContentSplitError, match="assay_header_ambiguous"):
        split_assay_sections("\n".join(rows), page_starts=(0, 2, 6))

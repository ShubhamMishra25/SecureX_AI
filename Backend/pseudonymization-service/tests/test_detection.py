from app.services import detection


def test_detects_employee_id():
    mentions = detection.detect("EMP_001 approved the payroll document.")
    assert [m.text for m in mentions] == ["EMP_001"]
    assert mentions[0].entity_type == "EMPLOYEE_ID"


def test_detects_email():
    mentions = detection.detect("Contact finance@securex.ai for details.")
    assert [m.text for m in mentions] == ["finance@securex.ai"]
    assert mentions[0].entity_type == "EMAIL"


def test_detects_pan_number():
    mentions = detection.detect("PAN: ABCDE1234F")
    assert [m.text for m in mentions] == ["ABCDE1234F"]
    assert mentions[0].entity_type == "PAN_NUMBER"


def test_detects_multiple_types():
    text = "EMP_002 sent the report to niraj.chaudhari@corp.com"
    mentions = detection.detect(text)
    types = {m.entity_type for m in mentions}
    assert {"EMPLOYEE_ID", "EMAIL"} <= types


def test_no_false_positives_on_plain_text():
    assert detection.detect("This is a completely ordinary sentence.") == []


def test_dedupe_overlapping_spans():
    text = "AC 123456789"
    mentions = detection.detect(text)
    spans = [(m.start, m.end) for m in mentions]
    for i, (start, end) in enumerate(spans):
        for other_start, other_end in spans[i + 1 :]:
            assert end <= other_start or start >= other_end

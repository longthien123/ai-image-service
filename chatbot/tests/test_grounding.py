from chatbot_core.contracts import Chunk, GroundedClaim, GroundedDraft, ResponseStatus, RetrievedChunk
from chatbot_core.embeddings import HashingEmbedder
from chatbot_core.grounding import ClaimValidator, GroundingMode
from chatbot_core.jsonutil import extract_json_object

SOURCE = (
    "Người dùng được yêu cầu hoàn tiền cho gói dịch vụ trả phí trong vòng 7 ngày kể từ ngày thanh toán "
    "nếu chưa sử dụng quá 20% hạn mức của gói."
)
CHUNKS = [RetrievedChunk(chunk=Chunk(chunk_id="dk#6", doc_id="dk", title="Điều khoản", section="Điều 5", text=SOURCE))]


def validate(*claims):
    draft = GroundedDraft(answer="x", claims=[GroundedClaim(text=t, sources=s) for t, s in claims])
    return ClaimValidator(HashingEmbedder(), GroundingMode.LEXICAL).validate(draft, CHUNKS)


def test_supported_claim_survives_with_citation():
    r = validate(("Người dùng được yêu cầu hoàn tiền trong vòng 7 ngày kể từ ngày thanh toán.", ["dk#6"]))
    assert r.status == ResponseStatus.GROUNDED and r.verified
    assert r.citations[0].source_id == "dk#6" and r.citations[0].section == "Điều 5"


def test_unknown_source_is_dropped():
    assert validate(("Hoàn tiền trong 7 ngày.", ["khong-ton-tai#1"])).status == ResponseStatus.ABSTAINED


def test_fabricated_number_is_dropped():
    r = validate(("Người dùng được yêu cầu hoàn tiền trong vòng 30 ngày kể từ ngày thanh toán.", ["dk#6"]))
    assert r.status == ResponseStatus.ABSTAINED


def test_unsupported_claim_is_dropped_but_good_one_kept():
    r = validate(
        ("Hoàn tiền được thực hiện bằng tiền mặt tại văn phòng công ty.", ["dk#6"]),
        ("Người dùng được yêu cầu hoàn tiền nếu chưa sử dụng quá 20% hạn mức của gói.", ["dk#6"]),
    )
    assert r.status == ResponseStatus.GROUNDED
    assert len(r.claims) == 1 and "20%" in r.answer


def test_json_extraction_tolerates_fences_and_prose():
    assert extract_json_object('Đây là kết quả:\n```json\n{"answer": "a", "claims": []}\n```') == {"answer": "a", "claims": []}
    assert extract_json_object('xx {"a": "}"} yy') == {"a": "}"}

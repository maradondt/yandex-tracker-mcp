import re
from typing import Any

import pytest
from aiohttp import FormData
from aioresponses import aioresponses

from mcp_tracker.tracker.custom.client import TrackerClient
from mcp_tracker.tracker.custom.errors import IssueNotFound
from mcp_tracker.tracker.proto.types.issues import IssueAttachment
from tests.aioresponses_utils import RequestCapture

UPLOAD_URL = re.compile(
    r"^https://api\.tracker\.yandex\.net/v3/issues/TEST-123/attachments\?"
)


def attachment_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "self": "https://api.tracker.yandex.net/v3/issues/TEST-123/attachments/42",
        "id": "42",
        "name": "report.png",
        "content": "https://api.tracker.yandex.net/v3/issues/TEST-123/attachments/42/report.png",
        "createdBy": {
            "self": "https://api.tracker.yandex.net/v3/users/1234567890",
            "id": "user123",
            "display": "Test User",
        },
        "createdAt": "2023-01-01T12:00:00.000+0000",
        "mimetype": "image/png",
        "size": 5,
    }
    payload.update(overrides)
    return payload


def multipart_text(form: Any) -> str:
    assert isinstance(form, FormData)
    return form().decode()


class TestIssueAddAttachment:
    async def test_uploads_the_file_as_multipart(
        self, tracker_client: TrackerClient
    ) -> None:
        capture = RequestCapture(status=201, payload=attachment_payload())

        with aioresponses() as m:
            m.post(UPLOAD_URL, callback=capture.callback)

            result = await tracker_client.issue_add_attachment(
                "TEST-123", file_name="report.png", data=b"hello"
            )

        assert result == IssueAttachment.model_validate(attachment_payload())
        capture.assert_called_once()
        request = capture.last_request
        request.assert_param("filename", "report.png")
        body = multipart_text(request.data)
        assert 'name="file"; filename="report.png"' in body
        assert "Content-Type: image/png" in body
        assert body.endswith("hello")

    async def test_unknown_extension_is_sent_as_octet_stream(
        self, tracker_client: TrackerClient
    ) -> None:
        capture = RequestCapture(status=201, payload=attachment_payload(name="blob"))

        with aioresponses() as m:
            m.post(UPLOAD_URL, callback=capture.callback)

            await tracker_client.issue_add_attachment(
                "TEST-123", file_name="blob", data=b"hello"
            )

        body = multipart_text(capture.last_request.data)
        assert "Content-Type: application/octet-stream" in body

    async def test_non_ascii_name_goes_into_the_query_unchanged(
        self, tracker_client: TrackerClient
    ) -> None:
        capture = RequestCapture(
            status=201, payload=attachment_payload(name="отчёт.png")
        )

        with aioresponses() as m:
            m.post(UPLOAD_URL, callback=capture.callback)

            result = await tracker_client.issue_add_attachment(
                "TEST-123", file_name="отчёт.png", data=b"hello"
            )

        capture.last_request.assert_param("filename", "отчёт.png")
        assert result.name == "отчёт.png"

    async def test_unknown_issue_raises_issue_not_found(
        self, tracker_client: TrackerClient
    ) -> None:
        with aioresponses() as m:
            m.post(UPLOAD_URL, status=404)

            with pytest.raises(IssueNotFound):
                await tracker_client.issue_add_attachment(
                    "TEST-123", file_name="report.png", data=b"hello"
                )

    @pytest.mark.parametrize(
        "issue_id",
        ["TEST-1/../../v3/myself", "TEST-1?x=1", "TEST", "ТЕСТ-123"],
    )
    async def test_malformed_issue_key_is_refused_without_a_request(
        self, tracker_client: TrackerClient, issue_id: str
    ) -> None:
        with aioresponses() as m:
            with pytest.raises(IssueNotFound) as exc_info:
                await tracker_client.issue_add_attachment(
                    issue_id, file_name="report.png", data=b"hello"
                )

        assert exc_info.value.issue_id == issue_id
        assert not m.requests

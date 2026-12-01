"""Work package attachments (list, metadata, download, upload, delete). Part of OpenProjectClient (issue #35)."""

import json
import logging
from typing import Any, Dict, Optional

import aiohttp

from src.api.errors import OpenProjectAPIError
from src.api.transport import ATTACHMENT_TIMEOUT, Transport

logger = logging.getLogger(__name__)


class AttachmentsGateway(Transport):
    """Work package attachments (list, metadata, download, upload, delete)."""

    async def list_work_package_attachments(self, work_package_id: int) -> Dict[str, Any]:
        """
        List attachments of a work package.

        Args:
            work_package_id: The work package ID

        Returns:
            Dict: Collection of attachment resources
        """
        return await self._request(
            "GET", f"/work_packages/{work_package_id}/attachments"
        )

    async def get_attachment(self, attachment_id: int) -> Dict[str, Any]:
        """
        Retrieve a single attachment's metadata.

        Args:
            attachment_id: The attachment ID

        Returns:
            Dict: Attachment metadata
        """
        return await self._request("GET", f"/attachments/{attachment_id}")

    async def download_attachment(self, attachment_id: int) -> Dict[str, Any]:
        """
        Download an attachment's binary content.

        The ``/attachments/{id}/content`` endpoint usually answers with a redirect
        to the real storage location (local disk or external object storage). The
        redirect is followed manually so that the ``Authorization`` header is not
        forwarded to third-party storage, which would otherwise reject the request.

        Args:
            attachment_id: The attachment ID

        Returns:
            Dict with keys ``content`` (bytes), ``file_name`` (str) and
            ``content_type`` (str).
        """
        # Fetch metadata first to learn the file name and content type.
        meta = await self.get_attachment(attachment_id)
        file_name = meta.get("fileName", f"attachment-{attachment_id}")
        content_type = meta.get("contentType", "application/octet-stream")

        url = f"{self.base_url}/api/v3/attachments/{attachment_id}/content"
        response = await self._send(
            "GET", url, headers=self.headers, allow_redirects=False,
            timeout=ATTACHMENT_TIMEOUT,
        )
        if response.status in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            if not location:
                raise OpenProjectAPIError(
                    response.status,
                    "Attachment content redirect is missing a Location header",
                )
            # Follow the redirect WITHOUT auth headers (external storage).
            response = await self._send(
                "GET", location, allow_redirects=True, timeout=ATTACHMENT_TIMEOUT
            )
        if response.status >= 400:
            raise OpenProjectAPIError(
                response.status,
                self._format_error_message(response.status, response.text),
            )
        content = response.body

        return {
            "content": content,
            "file_name": file_name,
            "content_type": content_type,
        }

    async def upload_attachment(
        self,
        work_package_id: int,
        file_content: bytes,
        file_name: str,
        description: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Upload a file as an attachment to a work package (multipart/form-data).

        Args:
            work_package_id: The work package ID
            file_content: Raw bytes of the file
            file_name: File name to store in OpenProject
            description: Optional attachment description
            content_type: Optional MIME type of the file

        Returns:
            Dict: The created attachment resource
        """
        url = f"{self.base_url}/api/v3/work_packages/{work_package_id}/attachments"

        metadata: Dict[str, Any] = {"fileName": file_name}
        if description:
            metadata["description"] = {"raw": description}

        form = aiohttp.FormData()
        form.add_field(
            "metadata", json.dumps(metadata), content_type="application/json"
        )
        form.add_field(
            "file",
            file_content,
            filename=file_name,
            content_type=content_type or "application/octet-stream",
        )

        # For multipart we must NOT send the JSON Content-Type header; aiohttp sets
        # the multipart boundary itself. Keep auth/accept/user-agent only.
        headers = {
            "Authorization": self.headers["Authorization"],
            "Accept": "application/json",
            "User-Agent": self.headers["User-Agent"],
        }

        response = await self._send(
            "POST", url, headers=headers, data=form, timeout=ATTACHMENT_TIMEOUT
        )
        return self._parse_json_response(response)

    async def delete_attachment(self, attachment_id: int) -> bool:
        """
        Delete an attachment.

        Args:
            attachment_id: The attachment ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/attachments/{attachment_id}")
        return True

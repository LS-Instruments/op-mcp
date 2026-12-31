"""A file storage made inside the test container, for the files linked to work
packages (#707).

OpenProject asks a storage about every linked file, as the user who asks, so
the recorder (tests/contract/record_fixtures.py) and the integration test
need one that answers. There is no real one: ``FakeStorage`` runs a small
server in the OpenProject container that speaks the two Nextcloud calls
OpenProject makes (the files' state, the signed-in user), and links files of
made-up storages to a work package. Every name, address and token is made up,
and nothing leaves the container.

The storages it makes, by key:

- ``up``: the administrator is signed in, and the storage answers;
- ``new``: the administrator never signed in;
- ``expired``: signed in, but the storage refuses the sign-in (401);
- ``broken``: signed in, but the storage fails (500);
- ``slow``: signed in, but the storage answers after OpenProject has given up;
- ``onedrive``: a OneDrive one, never signed in: OpenProject can't say where
  its files are without a sign-in.

Signing in leaves a token and a remote identity, as here: OpenProject 15 calls
a user without the identity "not connected", token or not.

OpenProject 17 and later refuse to call a private address unless the server's
setting allows it: tests/openproject_container.py starts the container with
127.0.0.1 allowed.
"""

import json
import random
import re
import secrets
import time
from typing import Any

import openproject_container as oc

# How long the slow storage waits: OpenProject gives up on an answer after 3
# seconds (its httpx_read_timeout).
SLOW_SECONDS = 6
# The server ends on its own after this long, should nobody stop it.
LIFETIME_SECONDS = 1200

MODIFIED = 1_760_000_000  # 2025-10-09T08:53:20Z
CREATED = 1_750_000_000

_SERVER = r"""
require 'socket'; require 'json'
port, slow, lifetime, modified, created = ARGV.map(&:to_i)
file = lambda do |id, name, mime|
  {status: 'OK', statuscode: 200, id: id.to_i, name: name, mtime: modified, ctime: created,
   mimetype: mime, size: 4096, owner_name: 'Storage Owner', owner_id: 'owner',
   modifier_name: 'Storage Editor', modifier_id: 'editor', dav_permissions: 'RGDNVW',
   path: "files/Contract/#{name}"}
end
known = {
  '7101' => file.('7101', 'Contract plan.pdf', 'application/pdf'),
  '7102' => file.('7102', 'Contract drawings', 'application/x-op-directory'),
  '7103' => {status: 'Forbidden', statuscode: 403},
  '7104' => {status: 'Not Found', statuscode: 404}
}
Thread.new { sleep lifetime; exit! }
server = TCPServer.new('127.0.0.1', port)
loop do
  Thread.new(server.accept) do |socket|
    _, path = socket.gets.to_s.split
    length = 0
    while (line = socket.gets) && line != "\r\n"
      length = line.split(':', 2).last.to_i if line.downcase.start_with?('content-length:')
    end
    body = length.positive? ? socket.read(length) : ''
    kind = path.to_s.split('/')[1].to_s.split('-').first
    sleep slow if kind == 'slow'
    status, type, answer =
      if kind == 'quit' || kind == 'ready' then ['200 OK', 'text/plain', kind]
      elsif kind == 'expired' then ['401 Unauthorized', 'text/plain', '']
      elsif kind == 'broken' then ['500 Internal Server Error', 'text/plain', '']
      elsif path.end_with?('/cloud/user')
        ['200 OK', 'text/xml', '<?xml version="1.0"?><ocs><meta><status>ok</status><statuscode>100</statuscode></meta><data><id>editor</id></data></ocs>']
      else
        ids = (JSON.parse(body)['fileIds'] rescue []).map(&:to_s)
        data = ids.to_h { |id| [id, known.fetch(id, {status: 'Not Found', statuscode: 404})] }
        ['200 OK', 'application/json', {ocs: {meta: {status: 'ok', statuscode: 100, message: 'OK'}, data: data}}.to_json]
      end
    socket.write "HTTP/1.1 #{status}\r\nContent-Type: #{type}\r\nContent-Length: #{answer.bytesize}\r\nConnection: close\r\n\r\n#{answer}"
    socket.close
    exit! if kind == 'quit'
  rescue SystemCallError, IOError
    nil
  end
end
"""

_ASK = "require 'net/http'; puts Net::HTTP.get(URI('http://127.0.0.1:%d/%s')) rescue exit(1)"

# The files linked, by storage: the ID in the storage and what OpenProject
# last knew of the file, None where it never learned it.
LINKED: dict[str, list[tuple[str, str | None, str | None]]] = {
    "up": [
        ("7101", "Contract plan (old name).pdf", "application/pdf"),
        ("7102", "Contract drawings", "application/x-op-directory"),
        ("7103", "Contract salaries.xlsx", "application/vnd.ms-excel"),
        ("7104", "Contract draft.docx", None),
    ],
    "new": [("7201", "Contract notes.md", "text/markdown")],
    "expired": [("7301", "Contract offer.pdf", "application/pdf")],
    "broken": [("7401", None, None)],
    "slow": [("7501", "Contract film.mp4", "video/mp4")],
    "onedrive": [("7601", "Contract sheet.xlsx", "application/vnd.ms-excel")],
}
_SIGNED_IN = ("up", "expired", "broken", "slow")


class FakeStorage:
    """The server and what it linked; ``close`` removes all of it."""

    def __init__(self, container: str) -> None:
        self.container = container
        self.tag = secrets.token_hex(3)
        self.port = random.randint(20_000, 29_999)  # noqa: S311
        self.storages: dict[str, int] = {}
        oc._docker(
            *("exec", "-d", "-u", "app", container, "ruby", "-e", _SERVER, "--"),
            *(str(self.port), str(SLOW_SECONDS), str(LIFETIME_SECONDS)),
            *(str(MODIFIED), str(CREATED)),
        )
        for _ in range(40):
            if self._ask("ready"):
                return
            time.sleep(0.25)
        raise oc.OpenProjectHarnessError("the made-up storage didn't start")

    def _ask(self, path: str) -> bool:
        asked = oc._docker(
            *("exec", self.container, "ruby", "-e", _ASK % (self.port, path)),
            check=False,
        )
        return path in asked.stdout

    @staticmethod
    def allowed(container: str) -> bool:
        """Whether OpenProject may call the server: False for a container that
        was started without the setting (a kept one from before #707)."""
        name = "OPENPROJECT_SSRF__PROTECTION__IP__ALLOWLIST"
        asked = oc._docker("exec", container, "printenv", name, check=False)
        return "127.0.0.1" in asked.stdout

    def _json(self, ruby: str) -> dict[str, Any]:
        result = oc.rails_runner(self.container, ruby)
        match = re.search(r"^JSON=(.*)$", result.stdout, re.M)
        assert match, (result.stdout[-500:], result.stderr[-500:])
        return json.loads(match.group(1))

    def link(self, project_id: int, work_packages: dict[str, int]) -> dict[str, int]:
        """Make a storage per key of ``work_packages``, and link its LINKED
        files to the work package; returns the file links' IDs, by the
        file's ID in the storage."""
        links: dict[str, int] = {}
        for key, work_package in work_packages.items():
            files = json.dumps(json.dumps(LINKED[key]))
            made = self._json(f"""
project = Project.find({int(project_id)}); admin = User.find_by(login: 'admin'); User.current = admin
klass = {"Storages::OneDriveStorage" if key == "onedrive" else "Storages::NextcloudStorage"}
host = {"nil" if key == "onedrive" else f"'http://127.0.0.1:{self.port}/{key}-{self.tag}/'"}
storage = klass.new(name: "Contract {key} {self.tag}", host: host, creator: admin)
storage.assign_attributes(tenant_id: 'made-up-tenant', drive_id: 'made-up-drive') if storage.respond_to?(:tenant_id=)
storage.save!(validate: false)
client = OAuthClient.create!(client_id: "made-up-{key}-{self.tag}", client_secret: 'made-up', integration: storage)
if {"true" if key in _SIGNED_IN else "false"}
  OAuthClientToken.new(user: admin, oauth_client: client, access_token: 'made-up', refresh_token: 'made-up', expires_in: 360000, token_type: 'bearer').save!(validate: false)
  RemoteIdentity.create!(user: admin, auth_source: client, integration: storage, origin_user_id: 'editor')
end
Storages::ProjectStorage.new(project: project, storage: storage, creator: admin, project_folder_mode: 'inactive').save!(validate: false)
links = JSON.parse({files}).to_h do |id, name, mime|
  link = Storages::FileLink.create!(storage: storage, creator: admin, container_id: {int(work_package)}, container_type: 'WorkPackage',
    origin_id: id, origin_name: name, origin_mime_type: mime,
    origin_last_modified_by_name: name && 'Known Editor', origin_updated_at: name && Time.utc(2025, 6, 2, 9, 30))
  [id, link.id]
end
puts 'JSON=' + {{storage: storage.id, links: links}}.to_json
""")
            self.storages[key] = made["storage"]
            links |= made["links"]
        return links

    def close(self) -> None:
        """Stop the server and remove the storages and their links, which
        belong to the whole instance."""
        ids = json.dumps(list(self.storages.values()))
        try:
            oc.rails_runner(
                self.container,
                f"""
ids = {ids}
Storages::FileLink.where(storage_id: ids).delete_all
Storages::ProjectStorage.where(storage_id: ids).delete_all
RemoteIdentity.where(integration_type: 'Storages::Storage', integration_id: ids).delete_all
clients = OAuthClient.where(integration_type: 'Storages::Storage', integration_id: ids)
OAuthClientToken.where(oauth_client_id: clients.pluck(:id)).delete_all
clients.delete_all
Storages::Storage.where(id: ids).delete_all
""",
            )
        finally:
            self._ask("quit")

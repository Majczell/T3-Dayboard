"""What the dashboard server refuses: requests not addressed to it, and links that are not T3 threads."""

import io
import unittest
from typing import Any, Dict, List, Tuple
from unittest import mock

from support import Sandbox

import server


class Requests(Sandbox):
    def request(self, method: str, path: str, host: str, body: bytes = b"") -> Tuple[int, Any]:
        handler = object.__new__(server.Handler)
        handler.path = path
        handler.headers = {"Host": host, "Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        sent: List[Tuple[int, Any]] = []
        handler.send_json = lambda payload, status=200: sent.append((status, payload))
        getattr(handler, "do_" + method)()
        return sent[0]

    def test_a_request_under_another_name_reads_nothing(self) -> None:
        plans: Dict[str, Any] = {"projects": ["private"]}
        with mock.patch.object(server, "projects_state", return_value=plans):
            self.assertEqual(self.request("GET", "/api/projects", f"127.0.0.1:{server.PORT}"), (200, plans))
            self.assertEqual(self.request("GET", "/api/projects", f"localhost:{server.PORT}"), (200, plans))
            self.assertEqual(self.request("GET", "/api/projects", f"evil.example:{server.PORT}")[0], 403)
        with mock.patch.object(server.subprocess, "run") as run:
            status, _ = self.request("POST", "/api/open", "evil.example", b'{"link": "t3-thread://v2/env/thread"}')
            self.assertEqual(status, 403)
            run.assert_not_called()

    def test_only_a_t3_thread_link_is_opened(self) -> None:
        with mock.patch.object(server.subprocess, "run") as run:
            run.return_value.returncode = 0
            for link in ("https://example.com", "t3-thread://v2/env/thread; rm -rf ~", "file:///etc/passwd", ""):
                self.assertEqual(server.open_thread(link), "bad_link")
            run.assert_not_called()
            self.assertIsNone(server.open_thread("t3-thread://v2/env-1/mcp:launch:abc"))
            self.assertEqual(run.call_args[0][0], ["open", "t3code://threads/env-1/mcp:launch:abc"])

    def test_a_body_that_is_not_an_object_is_answered_not_crashed_on(self) -> None:
        for body in (b"[]", b"null", b"5", b"not json"):
            status, _ = self.request("POST", "/api/open", f"127.0.0.1:{server.PORT}", body)
            self.assertEqual(status, 409)


if __name__ == "__main__":
    unittest.main()

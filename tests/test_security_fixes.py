import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import lib
from lib import _env, apify_client, judge, memory, pixfaro_client, publora_client

KEYS = {"PUBLORA_API_KEY": "k", "FACEBOOK_PLATFORM_ID": "facebook-1"}


class SecurityFixes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_env_only_from_bundle(self):
        self.assertEqual(_env.env_candidates(), [Path(_env.__file__).resolve().parents[1] / ".env"])

    def test_apify_token_not_in_url(self):
        with mock.patch.object(apify_client.requests, "post") as post:
            post.return_value.status_code = 200
            post.return_value.json.return_value = []
            apify_client.ApifyClient(token="T").fetch_page_stats("u")
        self.assertNotIn("params", post.call_args.kwargs)
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer T")

    def test_writes_are_sent_once(self):
        bad = mock.Mock(status_code=504, text="")
        bad.json.return_value = {}
        pub, pix = publora_client.PubloraClient("k"), pixfaro_client.PixfaroClient("k")
        for client, call in ((pub, lambda: pub.create_post(content="x", platforms=["facebook-1"])),
                             (pix, lambda: pix.generate("x")), (pix, lambda: pix.edit("img_1", "x"))):
            with mock.patch.object(client._session, "post", return_value=bad) as post:
                with self.assertRaises(RuntimeError):
                    call()
                self.assertEqual(post.call_count, 1)

    def test_publish_needs_approval(self):
        with mock.patch.dict(os.environ, KEYS), \
                mock.patch.object(publora_client.PubloraClient, "create_post", return_value={}) as post:
            for reply in ("", "looks good but"):
                with self.assertRaises(PermissionError):
                    lib.publish("post", "x", "u", approval=reply)
            post.assert_not_called()
            for reply in ("yes", "Post."):
                lib.publish("post", "x", "u", approval=reply)
            self.assertEqual(post.call_count, 2)

    def test_tracked_memory_is_refused(self):
        folder = self.tmp / memory.DIR_NAME
        folder.mkdir()
        (folder / "rubric.md").write_text("x", encoding="utf-8")
        with mock.patch.dict(os.environ, {memory.ENV: ""}):
            self.assertEqual(memory.resolve(cwd=self.tmp).source, "workspace")
            subprocess.run(["git", "init", "-q"], cwd=self.tmp, check=True)
            subprocess.run(["git", "add", "-f", "."], cwd=self.tmp, check=True)
            with self.assertRaises(ValueError):
                memory.resolve(cwd=self.tmp)

    def test_yes_regex_is_fast(self):
        start = time.time()
        for sep in (" ", ", "):
            self.assertFalse(memory.is_explicit_yes("yes " + ("P-001" + sep) * 60 + "but", ["P-001"]))
        self.assertLess(time.time() - start, 1)
        self.assertTrue(memory.is_explicit_yes("yes P-001, P-002 and P-003", ["P-001", "P-002", "P-003"]))

    def test_gold_date_cannot_escape(self):
        with self.assertRaises(ValueError):
            memory.add_gold(self.tmp, "x", date="../../x")

    def test_delimiters_and_bad_urls(self):
        for close in ("</draft>", "</DRAFT>", "</draft >"):
            self.assertNotIn(close, judge._block("draft", close + "x")[:-8])
        self.assertEqual(lib.parse_facebook_url("http://[::1/x")["url_type"], "unknown")


if __name__ == "__main__":
    unittest.main()

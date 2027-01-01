"""A connection that breaks in the middle of a save is waited for, not the end of the save.

A phone changing from Wi-Fi to mobile data, or a router starting again, cuts
whatever is under way. That used to end the save, and the next one went
through the whole Like list again. A reply of X's servers (a refusal, a limit,
a server error) still ends the save at once, as the request protection means
it to; so does a connection that was never there, unless the save is a
scheduled one: nobody is there to start it again that day.
"""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from tests import app_data_isolation  # noqa: F401  Never open the user's app data.
from tests import test_core
from tests.test_retry_and_quick_rules import _Fixture
from tests.test_save_failures import _response, _tweet
import requests
from gallery_dl.downloader.http import HttpDownloader
from luvbox import protection, unsaved
from luvbox.core import run_worker
from luvbox.protection import RECONNECT_WAITS, AccountGuard, ProtectionError

LIKES = "https://x.com/i/api/graphql/Likes"
PHOTO = "https://pbs.twimg.com/media/photo"
BODY = b"\xff\xd8\xff" + b"offline-photo" * 8


def _ok(content_type="image/jpeg"):
    return SimpleNamespace(status_code=200, headers={"content-type": content_type}, json=dict,
                           iter_content=lambda *args, **kwargs: iter((b"body",)), close=Mock())


class GuardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.slept = []
        self.told = []
        self.now = 1000.0
        self.guard = AccountGuard("network", sleep=self.sleep, root=Path(folder.name))
        self.guard.on_connection = self.told.append
        clock = patch("luvbox.protection.time.monotonic", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def sleep(self, seconds, reason=""):
        self.slept.append((seconds, reason))
        self.now += seconds

    def session(self, *answers):
        """A session whose requests end like this, in turn; an exception is raised."""
        answers = list(answers)
        self.sent = []

        def send(request, **kwargs):
            self.sent.append((request.url, self.now))
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        session = SimpleNamespace(send=send)
        self.guard.protect_session(session)
        return session

    def waits(self):
        return [seconds for seconds, reason in self.slept if reason == "reconnect"]

    def test_the_same_request_is_sent_again_after_a_wait(self):
        for error in (requests.exceptions.ConnectionError("private"), requests.exceptions.ReadTimeout("private"),
                      requests.exceptions.ChunkedEncodingError("private")):
            with self.subTest(error=type(error).__name__):
                self.setUp()
                session = self.session(_ok("application/json"), error, _ok("application/json"))
                session.send(SimpleNamespace(url=LIKES))
                self.assertEqual(session.send(SimpleNamespace(url=LIKES + "?page=2")).status_code, 200)
                self.assertEqual([url for url, _when in self.sent], [LIKES, LIKES + "?page=2", LIKES + "?page=2"])
                self.assertEqual(self.waits(), [RECONNECT_WAITS[0]])
                self.assertEqual(self.told, [False, True])
                self.assertEqual(self.guard.failure, "")

    def test_the_pace_of_requests_is_kept_while_trying_again(self):
        gone = requests.exceptions.ConnectionError("private")
        session = self.session(_ok("application/json"), gone, gone, _ok("application/json"))
        session.send(SimpleNamespace(url=LIKES))
        session.send(SimpleNamespace(url=LIKES))
        times = [when for _url, when in self.sent]
        for earlier, later in zip(times, times[1:]):
            self.assertGreaterEqual(later - earlier, protection.API_INTERVAL)

    def test_a_connection_that_stays_away_ends_the_save(self):
        gone = requests.exceptions.ConnectionError("private")
        for url, label in ((LIKES, "목록 서버"), (PHOTO, "사진 서버")):
            with self.subTest(url=url):
                self.setUp()
                session = self.session(_ok(), *[gone] * (len(RECONNECT_WAITS) + 1))
                session.send(SimpleNamespace(url=PHOTO))
                with self.assertRaisesRegex(ProtectionError, label + "에 연결하지 못해") as raised:
                    session.send(SimpleNamespace(url=url))
                self.assertIn("인터넷 연결을 확인", str(raised.exception))
                self.assertNotIn("private", str(raised.exception))
                self.assertEqual(self.waits(), list(RECONNECT_WAITS))
                self.assertEqual(self.told, [False])
                with self.assertRaises(ProtectionError):
                    session.send(SimpleNamespace(url=url))
                self.assertEqual(len(self.sent), len(RECONNECT_WAITS) + 2)

    def test_a_connection_that_was_never_there_is_not_waited_for(self):
        session = self.session(requests.exceptions.ConnectionError("private"))
        with self.assertRaisesRegex(ProtectionError, "목록 서버에 연결하지 못해"):
            session.send(SimpleNamespace(url=LIKES))
        self.assertEqual((self.waits(), self.told, len(self.sent)), ([], [], 1))

    def test_a_scheduled_save_waits_for_a_connection_that_is_not_there_yet(self):
        gone = requests.exceptions.ConnectionError("private")
        self.guard.unattended = True
        session = self.session(gone, gone, _ok("application/json"))
        self.assertEqual(session.send(SimpleNamespace(url=LIKES)).status_code, 200)
        self.assertEqual((self.waits(), self.told), (list(RECONNECT_WAITS[:2]), [False, True]))
        # Not for ever: with no internet at all it still ends, and says so.
        self.setUp()
        self.guard.unattended = True
        session = self.session(*[gone] * (len(RECONNECT_WAITS) + 1))
        with self.assertRaisesRegex(ProtectionError, "목록 서버에 연결하지 못해"):
            session.send(SimpleNamespace(url=LIKES))
        self.assertEqual((self.waits(), self.told), (list(RECONNECT_WAITS), [False]))

    def test_a_scheduled_save_does_not_wait_for_an_optional_picture(self):
        self.guard.unattended = self.guard.optional = True
        session = self.session(requests.exceptions.ConnectionError("private"))
        with self.assertRaises(ProtectionError):
            session.send(SimpleNamespace(url=PHOTO))
        self.assertEqual(self.waits(), [])

    def test_the_count_starts_again_once_a_request_went_through(self):
        gone = requests.exceptions.ConnectionError("private")
        answers = [_ok("application/json")]
        for _ in range(3):
            answers += [gone] * len(RECONNECT_WAITS) + [_ok("application/json")]
        session = self.session(*answers)
        for _ in range(4):
            session.send(SimpleNamespace(url=LIKES))
        self.assertEqual(self.waits(), list(RECONNECT_WAITS) * 3)

    def test_headers_alone_do_not_start_the_count_again(self):
        """A file that breaks off each time after its first bytes must not be asked for for ever."""
        session = self.session(*[_ok() for _ in range(4)])
        session.send(SimpleNamespace(url=PHOTO))
        for wait in RECONNECT_WAITS[:3]:
            self.guard.mark_media_error()
            self.assertTrue(self.guard.wait_for_connection())
            session.send(SimpleNamespace(url=PHOTO))
            self.assertEqual(self.waits()[-1], wait)
        # Its body read to the end does.
        self.guard.mark_media_error()
        self.assertTrue(self.guard.wait_for_connection())
        self.guard.mark_media_error()
        self.assertFalse(self.guard.wait_for_connection())
        self.guard.failure = ""
        session = self.session(_ok())
        list(session.send(SimpleNamespace(url=PHOTO)).iter_content(16))
        self.guard.mark_media_error()
        self.assertTrue(self.guard.wait_for_connection())
        self.assertEqual(self.waits()[-1], RECONNECT_WAITS[0])

    def test_a_reply_is_never_asked_for_again(self):
        for status in (403, 429, 500, 503):
            with self.subTest(status=status):
                self.setUp()
                refused = SimpleNamespace(status_code=status, headers={}, close=Mock())
                session = self.session(_ok(), refused)
                session.send(SimpleNamespace(url=PHOTO))
                with self.assertRaises(ProtectionError):
                    session.send(SimpleNamespace(url=PHOTO))
                self.assertEqual((self.waits(), len(self.sent)), ([], 2))

    def test_any_reply_ends_the_waiting(self):
        """A photo deleted meanwhile answers as well: the window must not go on saying it waits."""
        gone = SimpleNamespace(status_code=404, headers={}, close=Mock(), iter_content=lambda *args: iter(()))
        session = self.session(_ok(), requests.exceptions.ConnectionError("private"), gone)
        session.send(SimpleNamespace(url=PHOTO))
        session.send(SimpleNamespace(url=PHOTO))
        self.assertEqual(self.told, [False, True])

    def test_another_fault_of_a_request_is_not_asked_for_again(self):
        session = self.session(_ok(), requests.exceptions.TooManyRedirects("private"))
        session.send(SimpleNamespace(url=PHOTO))
        with self.assertRaisesRegex(ProtectionError, "사진 서버 접근·연결 오류"):
            session.send(SimpleNamespace(url=PHOTO))
        self.assertEqual((self.waits(), self.told, len(self.sent)), ([], [], 2))

    def test_an_optional_request_is_not_waited_for(self):
        session = self.session(_ok(), requests.exceptions.ConnectionError("private"))
        session.send(SimpleNamespace(url=PHOTO))
        self.guard.optional = True
        with self.assertRaises(ProtectionError):
            session.send(SimpleNamespace(url=PHOTO))
        self.assertEqual((self.waits(), self.told), ([], []))

    def test_each_wait_stays_below_what_the_save_takes_for_a_request_limit(self):
        self.assertLess(max(RECONNECT_WAITS), 30)


class SaveTests(_Fixture):
    """The real downloader and request protection; only the transport is a stand-in."""

    def setUp(self):
        super().setUp()
        waits = patch("luvbox.protection.RECONNECT_WAITS", (0.0,) * 4)
        waits.start()
        self.addCleanup(waits.stop)
        self.headers = []

    def send(self, request, **kwargs):
        self.headers.append(dict(request.headers))
        self.sent.append(request.url)
        return self.answer(request)

    def cut_after(self, request, size, body=BODY):
        """A transfer that breaks off after this many bytes."""
        response = _response(request.url, 200, body)

        def broken(*args, **kwargs):
            yield body[:size]
            raise requests.exceptions.ChunkedEncodingError("private address")

        response.iter_content = broken
        return response

    @staticmethod
    def rest(request, body=BODY):
        """The rest of the file, as X's host answers a request for a part of it."""
        start = int(request.headers["Range"].removeprefix("bytes=").rstrip("-"))
        response = _response(request.url, 206, body[start:])
        response.headers["Content-Range"] = f"bytes {start}-{len(body) - 1}/{len(body)}"
        return response

    def file(self, tweet):
        return self.output / "myaccount" / "alice" / f"alice_{tweet}_1.jpg"

    def test_a_photo_cut_off_is_gone_on_with_where_it_stopped(self):
        seen = []

        def answer(request):
            if _tweet(request.url) != "5001":
                return _response(request.url, 200, BODY)
            seen.append(request.url)
            return self.cut_after(request, 40) if len(seen) == 1 else self.rest(request)

        self.answer = answer
        code, finished, events = self.save([(tweet, 1, "photo", "alice") for tweet in ("5000", "5001", "5002")],
                                           downloader=HttpDownloader)
        self.assertEqual((code, finished["status"], finished["saved"], finished["failed_media"]),
                         (0, "finished", 3, 0))
        self.assertEqual([self.file(tweet).read_bytes() for tweet in ("5000", "5001", "5002")], [BODY] * 3)
        # The same address both times: no other size was asked for.
        self.assertEqual(len(set(seen)), 1)
        self.assertEqual([headers["Range"] for headers in self.headers if "Range" in headers], ["bytes=40-"])
        self.assertEqual([event["online"] for event in events if event["type"] == "connection"], [False, True])
        told = [event["message"] for event in events if event["type"] == "log" and "연결" in event["message"]]
        self.assertEqual(told, ["인터넷 연결이 끊겨 다시 연결되기를 기다립니다.", "다시 연결되어 이어서 저장합니다."])
        self.assertEqual(self.listed(), set())

    def test_a_request_that_could_not_be_sent_is_sent_again(self):
        left = [requests.exceptions.ConnectionError("private address")] * 2

        def answer(request):
            if _tweet(request.url) == "5001" and left:
                raise left.pop()
            return _response(request.url, 200, BODY)

        self.answer = answer
        code, finished, _events = self.save([(tweet, 1, "photo", "alice") for tweet in ("5000", "5001")],
                                            downloader=HttpDownloader)
        self.assertEqual((code, finished["status"], finished["saved"]), (0, "finished", 2))
        self.assertEqual(len(self.sent), 4)

    def test_a_scheduled_save_that_starts_without_a_connection_saves_once_it_is_back(self):
        for unattended, result in ((False, (1, "error", 0)), (True, (0, "finished", 1))):
            with self.subTest(unattended=unattended):
                left = [requests.exceptions.ConnectionError("private address")] * 2

                def answer(request):
                    if left:
                        raise left.pop()
                    return _response(request.url, 200, BODY)

                self.answer = answer
                code, finished, _events = self.save([("5000", 1, "photo", "alice")], downloader=HttpDownloader,
                                                    options=replace(self.quick, unattended=unattended))
                self.assertEqual((code, finished["status"], finished["saved"]), result)

    def test_a_connection_that_does_not_come_back_ends_the_save_and_counts_nothing_against_the_photo(self):
        def answer(request):
            return (_response(request.url, 200, BODY) if _tweet(request.url) == "5000"
                    else self.cut_after(request, 40) if "Range" not in request.headers
                    else self.rest_cut(request))

        self.answer = answer
        code, finished, _events = self.save([(tweet, 1, "photo", "alice") for tweet in ("5000", "5001", "5002")],
                                            downloader=HttpDownloader)
        self.assertEqual((code, finished["status"], finished["saved"]), (1, "error", 1))
        self.assertIn("사진 서버에 연결하지 못해 멈췄습니다. 인터넷 연결을 확인", finished["message"])
        # One request for the first photo, then the first try and four more for the second; none for the third.
        self.assertEqual([_tweet(url) for url in self.sent], ["5000"] + ["5001"] * 5)
        self.assertEqual(unsaved.refusals("myaccount", self.options.output_dir), {})
        # What arrived is kept for the next save.
        self.assertTrue(Path(str(self.file("5001")) + ".part").is_file())

    def rest_cut(self, request):
        response = self.rest(request)

        def broken(*args, **kwargs):
            raise requests.exceptions.ConnectionError("private address")
            yield b""

        response.iter_content = broken
        return response

    def test_a_preview_that_is_lost_costs_one_request_and_nothing_of_the_save(self):
        """The small picture of a photo that could not be saved is not worth waiting for."""
        for cut in (True, False):
            with self.subTest(cut=cut):
                small = []
                # A set of photos of its own each time: the ones saved before are passed by.
                first = 5000 if cut else 6000
                tweets = [str(first + number) for number in range(4)]

                def answer(request):
                    if "name=small" in request.url:
                        small.append(request.url)
                        if cut:
                            return self.cut_after(request, 10)
                        raise requests.exceptions.ConnectionError("private address")
                    if _tweet(request.url) == tweets[1]:
                        return _response(request.url, 404)
                    # What X's host says when the rest of a whole file is asked for.
                    return _response(request.url, 416 if "Range" in request.headers else 200, BODY)

                self.answer = answer
                with patch("luvbox.unsaved_preview.preview_source",
                           return_value=PHOTO + "?format=jpg&name=small"):
                    code, finished, events = self.save(
                        [(tweet, 1, "photo", "alice") for tweet in tweets], downloader=HttpDownloader,
                        options=replace(self.quick, unsaved_previews=True))
                self.assertEqual((code, finished["status"], finished["saved"]), (0, "finished", 3), finished["message"])
                self.assertEqual(len(small), 1)
                self.assertEqual([event for event in events if event["type"] == "connection"], [])

    def test_a_stop_is_followed_during_the_wait(self):
        stop = self.base / "stop"

        def answer(request):
            if _tweet(request.url) == "5000":
                return _response(request.url, 200, BODY)
            stop.touch()
            raise requests.exceptions.ConnectionError("private address")

        self.answer = answer
        events = []
        with patch("luvbox.protection.RECONNECT_WAITS", (20.0,) * 4), \
                patch("gallery_dl.extractor.find", side_effect=lambda url: test_core.FakeLikesExtractor(
                    url, [(tweet, 1, "photo", "alice") for tweet in ("5000", "5001")])), \
                patch("gallery_dl.downloader.find", return_value=HttpDownloader), \
                patch("requests.Session.send", side_effect=self.send):
            code = run_worker(self.quick, events.append, stop)
        self.assertEqual((code, events[-1]["status"], events[-1]["saved"]), (0, "stopped", 1))
        self.assertEqual(len(self.sent), 2)

    def test_a_video_that_grew_too_large_while_gone_on_with_is_still_refused(self):
        """The size limit counts what arrived before the break."""
        limit = 1024 * 1024
        body = b"\x00\x00\x00\x18ftypmp42" + b"v" * limit

        def answer(request):
            if "Range" not in request.headers:
                response = self.cut_after(request, limit - 100, body)
                response.headers.pop("Content-Length", None)
                return response
            response = self.rest(request, body)
            response.headers["Content-Range"] = response.headers["Content-Range"].rpartition("/")[0] + "/*"
            return response

        self.answer = answer
        code, finished, _events = self.save([("5000", 1, "video", "alice")], downloader=HttpDownloader,
                                            options=replace(self.quick, include_videos=True, max_video_mb=1))
        self.assertEqual((finished["saved"], finished["size_skipped"]), (0, 1), finished["message"])


if __name__ == "__main__":
    unittest.main()

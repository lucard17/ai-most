"""Telegram Bot API transport shared by waiting reminders and personal mentions."""
import json
import urllib.error
import urllib.request


class TelegramError(RuntimeError):
    def __init__(self, status=0, retry_after=0):
        self.status = status
        self.retry_after = retry_after
        super().__init__(f"Telegram request failed (HTTP {status or 'unavailable'})")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(token, method, payload, timeout=10):
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    status = 200
    try:
        try:
            with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as response:
                body = json.load(response)
        except urllib.error.HTTPError as error:
            status = error.code
            with error:
                try:
                    body = json.load(error)
                except (ValueError, OSError):
                    body = {}
    except (ValueError, OSError):
        raise TelegramError(status if status != 200 else 0) from None
    if status != 200 or not isinstance(body, dict) or body.get("ok") is not True:
        params = body.get("parameters") if isinstance(body, dict) else None
        delay = params.get("retry_after") if isinstance(params, dict) else None
        raise TelegramError(status if status != 200 else 502, delay if type(delay) is int else 0)
    return body.get("result")

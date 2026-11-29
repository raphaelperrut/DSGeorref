"""Request body limit for every HTTP route (T21).

Pure ASGI: the declared Content-Length and the bytes actually received are both
bounded before any route runs, so a chunked or lying client cannot push more. Bodies
are small JSON documents; files enter only through registered workspace roots.
"""

from collections.abc import Awaitable, Callable
from typing import Any

MAX_BODY_BYTES = 256 * 1024

Message = dict[str, Any]
App = Callable[
    [Message, Callable[[], Awaitable[Message]], Callable[[Message], Awaitable[None]]],
    Awaitable[None],
]


class BodyLimit:
    def __init__(self, app: App, reject: App, limit: int = MAX_BODY_BYTES) -> None:
        self.app, self.reject, self.limit = app, reject, limit

    async def __call__(
        self,
        scope: Message,
        receive: Callable[[], Awaitable[Message]],
        send: Callable[[Message], Awaitable[None]],
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = [value for name, value in scope["headers"] if name == b"content-length"]
        if declared and (
            len(declared) > 1 or not declared[0].isdigit() or int(declared[0]) > self.limit
        ):
            await self.reject(scope, receive, send)
            return
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return  # client went away before the body ended
            body = message.get("body", b"")
            size += len(body)
            if size > self.limit:
                await self.reject(scope, receive, send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                message: Message = await receive()
                return message
            replayed = True
            return {"type": "http.request", "body": b"".join(chunks), "more_body": False}

        await self.app(scope, replay, send)

"""Loopback integration test. No Google credentials or network requests to Google."""
import asyncio
import os
import secrets
import socket
from unittest.mock import patch

import httpx
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    host = "127.0.0.1:%s" % sock.getsockname()[1]
    keys = {k: secrets.token_urlsafe(32) for k in ("CALENDAR", "ATLAS")}
    os.environ.update(STS_HOST=host, **{"STS_"+k: v for k, v in keys.items()})
    import server
    from test_server import DOC
    url = "http://" + host
    client = httpx.AsyncClient
    calls = []

    def fixture(req):
        import json
        if str(req.url) == server.META:
            assert req.headers["Metadata-Flavor"] == "Google"
            return httpx.Response(200, json={"access_token": "fixture"})
        assert req.method == "POST" and str(req.url) == server.ROOT + ":runQuery"
        assert req.headers["Authorization"] == "Bearer fixture"
        body = json.loads(req.content)["structuredQuery"]
        collection = body["from"][0]["collectionId"]
        assert [f["fieldPath"] for f in body["select"]["fields"]] == list(server.FIELDS[collection])
        calls.append(collection)
        return httpx.Response(200, json=[DOC, DOC])

    class LocalHTTP:
        @staticmethod
        def AsyncClient(**kwargs):
            return client(transport=httpx.MockTransport(fixture), **kwargs)

    async def verify(role, allowed, forbidden):
        async with client(headers={"X-STS-Key": keys[role]}, trust_env=False) as http:
            async with streamable_http_client(url+"/mcp", http_client=http) as (rx, tx, _):
                async with ClientSession(rx, tx) as session:
                    await session.initialize()
                    for name in allowed:
                        result = await session.call_tool(name, {})
                        assert not result.isError and "private" not in str(result)
                    assert (await session.call_tool(forbidden, {})).isError

    service = uvicorn.Server(uvicorn.Config(server.application(), access_log=False, log_level="warning"))
    with patch.object(server, "httpx", LocalHTTP):
        task = asyncio.create_task(service.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(15):
                while not service.started:
                    if task.done():
                        raise RuntimeError("Server startup failed")
                    await asyncio.sleep(.02)
                async with client(trust_env=False) as http:
                    assert (await http.get(url+"/v1/events")).status_code == 403
                    r = await http.get(url+"/v1/news", headers={"X-STS-Key":keys["ATLAS"]})
                    assert r.status_code == 200 and len(r.json()["items"]) == 2
                await asyncio.gather(verify("CALENDAR", ["get_events","check_duplicates"], "get_news"),
                                     verify("ATLAS", ["get_news"], "get_events"))
                assert sorted(calls) == ["events","events","posts","posts"]
        finally:
            service.should_exit = True
            await task
    print("OK: REST, MCP handshake, parallel roles, projected queries, denied calls")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    asyncio.run(main())

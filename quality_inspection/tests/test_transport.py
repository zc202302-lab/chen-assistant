import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.quality_inspection_proxy import forward


class TransportTests(unittest.TestCase):
    def test_proxy_passes_only_quality_cookie_and_streams_range(self):
        captured=[]
        def upstream(request):
            captured.append(request)
            class Stream(httpx.AsyncByteStream):
                async def __aiter__(self):yield b'test'
            return httpx.Response(206,stream=Stream(),headers={'Content-Type':'audio/wav','Content-Range':'bytes 0-3/4'})
        real_client=httpx.AsyncClient
        def client(**kwargs):return real_client(transport=httpx.MockTransport(upstream),**kwargs)
        app=FastAPI()
        @app.get('/quality-inspection/results/id/audio')
        async def endpoint(request:Request):return await forward(request)
        with patch('app.quality_inspection_proxy.httpx.AsyncClient',side_effect=client):
            with TestClient(app) as browser:
                result=browser.get('/quality-inspection/results/id/audio',headers={
                    'Cookie':'main-session=PRIVATE-MAIN-TOKEN; qi_session=QUALITY-TOKEN','Range':'bytes=0-3'})
        self.assertEqual(result.status_code,206)
        self.assertEqual(result.content,b'test')
        self.assertEqual(captured[0].headers['cookie'],'qi_session=QUALITY-TOKEN')
        self.assertEqual(str(captured[0].url),'http://127.0.0.1:8121/quality-inspection/results/id/audio')

    def test_unavailable_quality_service_returns_503(self):
        def unavailable(request):raise httpx.ConnectError('offline')
        real_client=httpx.AsyncClient
        app=FastAPI()
        @app.get('/quality-inspection')
        async def endpoint(request:Request):return await forward(request)
        with patch('app.quality_inspection_proxy.httpx.AsyncClient',side_effect=lambda **kw:real_client(transport=httpx.MockTransport(unavailable),**kw)):
            with TestClient(app) as browser:
                self.assertEqual(browser.get('/quality-inspection').status_code,503)


if __name__=='__main__':unittest.main()

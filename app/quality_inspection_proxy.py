"""Transport boundary only. No main-app credentials, database or storage are used."""
import httpx
from starlette.responses import HTMLResponse, StreamingResponse

PREFIX='/quality-inspection'
ALLOWED={'content-type','content-length','authorization','range','if-range','x-record-id','x-job-id','x-job-lease'}


async def forward(request):
    headers={k:v for k,v in request.headers.items() if k.lower() in ALLOWED}
    token=request.cookies.get('qi_session')
    if token:headers['cookie']='qi_session='+token
    headers['x-forwarded-proto']=request.url.scheme
    target='http://127.0.0.1:8121'+request.url.path
    if request.url.query:target+='?'+request.url.query
    client=httpx.AsyncClient(timeout=httpx.Timeout(180,connect=3),follow_redirects=False,trust_env=False)
    try:
        upstream=await client.send(client.build_request(request.method,target,headers=headers,content=request.stream()),stream=True)
    except httpx.HTTPError:
        await client.aclose()
        return HTMLResponse('<h1>推诿质检服务暂不可用</h1><p>质检服务尚未启动或正在维护。晨的助手其他功能不受影响。</p><a href="/">返回晨的助手</a>',status_code=503,headers={'Cache-Control':'no-store'})
    async def chunks():
        try:
            async for chunk in upstream.aiter_raw():yield chunk
        finally:
            await upstream.aclose();await client.aclose()
    response=StreamingResponse(chunks(),status_code=upstream.status_code)
    hop={'connection','transfer-encoding','keep-alive','proxy-authenticate','proxy-authorization','te','trailer','upgrade'}
    response.raw_headers=[(key,value) for key,value in upstream.headers.raw if key.decode().lower() not in hop]
    return response

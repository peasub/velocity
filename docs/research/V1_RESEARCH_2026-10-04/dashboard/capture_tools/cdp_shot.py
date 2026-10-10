"""Drive headless Chrome over CDP: open URL, wait for Streamlit to settle, full-page screenshot."""
import asyncio, base64, json, sys, time, urllib.request, subprocess, os
import websockets
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT=9333
async def main(url, out, width=1600, settle=8, max_wait=240, pre_js=None):
    tgt=json.loads(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/json/new?about:blank", method="PUT")).read())
    async with websockets.connect(tgt["webSocketDebuggerUrl"], max_size=2**30) as ws:
        mid=0
        async def call(method, **params):
            nonlocal mid; mid+=1; my=mid
            await ws.send(json.dumps({"id":my,"method":method,"params":params}))
            while True:
                msg=json.loads(await ws.recv())
                if msg.get("id")==my: return msg.get("result",{})
        async def js(expr):
            r=await call("Runtime.evaluate", expression=expr, returnByValue=True)
            return r.get("result",{}).get("value")
        await call("Page.enable")
        await call("Emulation.setDeviceMetricsOverride", width=width, height=1400, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        t0=time.time(); stable=0; last=None
        H_EXPR="""(()=>{const m=document.querySelector('section.stMain')||document.querySelector('[data-testid="stAppViewContainer"]')||document.body;
          const sk=document.querySelectorAll('[data-testid="stSkeleton"]').length;
          const run=!!document.querySelector('[data-testid="stStatusWidget"]');
          return JSON.stringify({h:m.scrollHeight, sk:sk, run:run});})()"""
        while time.time()-t0<max_wait:
            await asyncio.sleep(2)
            st=json.loads(await js(H_EXPR) or '{}')
            key=(st.get('h'),st.get('sk'),st.get('run'))
            if not st.get('run') and st.get('sk',1)==0 and key==last: stable+=1
            else: stable=0
            last=key
            if stable>=settle//2: break
        if pre_js:
            await js(pre_js); await asyncio.sleep(6)
            st=json.loads(await js(H_EXPR) or '{}')
        h=min(int(json.loads(await js(H_EXPR))['h'])+80, 30000)
        await call("Emulation.setDeviceMetricsOverride", width=width, height=h, deviceScaleFactor=1, mobile=False)
        await asyncio.sleep(5)
        shot=await call("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        open(out,"wb").write(base64.b64decode(shot["data"]))
        print(out, "height", h, "waited", round(time.time()-t0), "s")
    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/json/close/{tgt['id']}"))
if __name__=="__main__":
    url,out=sys.argv[1],sys.argv[2]
    pre=sys.argv[3] if len(sys.argv)>3 else None
    asyncio.run(main(url,out,pre_js=pre))

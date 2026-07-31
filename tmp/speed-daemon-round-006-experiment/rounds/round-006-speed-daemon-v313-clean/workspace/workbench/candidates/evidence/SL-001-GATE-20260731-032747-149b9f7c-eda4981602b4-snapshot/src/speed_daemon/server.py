import argparse,asyncio
from .session import Session
from .detector import Detector
from .dispatcher import Dispatcher
def run():
    ap=argparse.ArgumentParser(); ap.add_argument('--host',default='0.0.0.0'); ap.add_argument('--port',type=int,default=3000); a=ap.parse_args(); asyncio.run(main(a.host,a.port))
async def main(host,port):
    d=Dispatcher(); det=Detector(lambda t:d.send(t[1],t));
    async def h(r,w): await Session(r,w,det,d).run()
    s=await asyncio.start_server(h,host,port)
    async with s:
        await s.serve_forever()

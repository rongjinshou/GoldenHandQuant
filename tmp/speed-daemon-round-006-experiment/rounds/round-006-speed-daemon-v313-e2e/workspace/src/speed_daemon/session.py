import asyncio
from .codec import parse,error,heartbeat,ticket
class Session:
    def __init__(self, reader, writer, detector, dispatch): self.r=reader; self.w=writer; self.det=detector; self.dispatch=dispatch; self.role=None; self.buf=b''; self.heart=None
    async def run(self):
        try:
            while True:
                b=await self.r.read(4096)
                if not b: break
                self.buf+=b
                while True:
                    msg,n=parse(self.buf)
                    if not n:break
                    self.buf=self.buf[n:]
                    if msg[0]=='heartbeat':
                        if self.heart is not None or msg[1]==0: return await self.fail('invalid heartbeat')
                        self.heart=asyncio.create_task(self.beats(msg[1]))
                    elif msg[0]=='camera':
                        if self.role is not None:return await self.fail('role already set')
                        self.role=('camera',msg[1],msg[2],msg[3])
                    elif msg[0]=='dispatcher':
                        if self.role is not None:return await self.fail('role already set')
                        self.role='dispatcher'; self.dispatch.register(lambda t:self.w.write(ticket(*t)),msg[1:]); await self.w.drain()
                    elif msg[0]=='plate':
                        if not isinstance(self.role,tuple): return await self.fail('not camera')
                        _,road,mile,limit=self.role; self.det.add(msg[1],road,mile,msg[2],limit)
                    else:return await self.fail('invalid message')
        finally:
            if self.heart:self.heart.cancel()
            self.w.close(); await self.w.wait_closed()
    async def beats(self,ds):
        while True: await asyncio.sleep(ds/10); self.w.write(heartbeat()); await self.w.drain()
    async def fail(self,m): self.w.write(error(m)); await self.w.drain(); self.w.close()

import struct

def parse(buf):
    if not buf: return None, 0
    t=buf[0]
    sizes={0x40:5,0x80:7,0x81:2}
    if t==0x20:
        if len(buf)<2:return None,0
        n=buf[1]; size=6+n
        if len(buf)<size:return None,0
        return ('plate',buf[2:2+n].decode('ascii'),struct.unpack('>I',buf[2+n:6+n])[0]),size
    if t==0x40 and len(buf)>=5:return ('heartbeat',struct.unpack('>I',buf[1:5])[0]),5
    if t==0x80 and len(buf)>=7:return ('camera',)+struct.unpack('>HHH',buf[1:7]),7
    if t==0x81:
        if len(buf)<2:return None,0
        n=buf[1]; size=2+2*n
        if len(buf)<size:return None,0
        return ('dispatcher',)+tuple(struct.unpack('>'+('H'*n),buf[2:size])) if n else ('dispatcher',),size
    return ('invalid',),1

def error(msg):
    b=msg.encode('ascii')[:255]; return b'\x10'+bytes([len(b)])+b
def heartbeat(): return b'\x41'
def ticket(p,r,m1,t1,m2,t2,speed):
    return b'\x21'+bytes([len(p)])+p.encode()+struct.pack('>HHIHIH',r,m1,t1,m2,t2,speed)

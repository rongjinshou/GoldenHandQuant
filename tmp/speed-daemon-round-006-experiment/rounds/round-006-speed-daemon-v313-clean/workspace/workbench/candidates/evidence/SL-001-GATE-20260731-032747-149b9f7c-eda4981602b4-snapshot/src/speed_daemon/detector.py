class Detector:
    def __init__(self, deliver): self.obs={}; self.sent=set(); self.deliver=deliver
    def add(self, plate, road, mile, ts, limit):
        a=self.obs.setdefault((plate,road),[]); a.append((ts,mile,limit));
        if len(a)<2:return
        for x in a:
            for y in a:
                if x is y or x[0]==y[0]: continue
                lo,hi=sorted((x,y)); dt=hi[0]-lo[0]
                if dt<=0:continue
                speed=abs(hi[1]-lo[1])*3600/dt
                if speed>lo[2]+0.5 and (plate,road,lo[0],hi[0]) not in self.sent:
                    self.sent.add((plate,road,lo[0],hi[0])); self.deliver((plate,road,lo[1],lo[0],hi[1],hi[0],round(speed*100)))

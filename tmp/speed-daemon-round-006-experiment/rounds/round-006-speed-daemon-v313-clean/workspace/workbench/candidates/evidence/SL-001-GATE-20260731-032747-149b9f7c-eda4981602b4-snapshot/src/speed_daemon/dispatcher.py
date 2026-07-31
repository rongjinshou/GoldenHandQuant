class Dispatcher:
    def __init__(self): self.byroad={}; self.pending={}
    def register(self, writer, roads):
        for r in roads:
            self.byroad.setdefault(r,[]).append(writer)
            for t in self.pending.pop(r,[]): writer(t)
    def send(self, road, ticket):
        ds=self.byroad.get(road,[])
        if ds: ds[0](ticket)
        else:self.pending.setdefault(road,[]).append(ticket)

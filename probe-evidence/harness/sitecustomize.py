import sys
def guard(event,args):
    if event in ("socket.connect","socket.getaddrinfo","socket.bind"):
        raise PermissionError("Independent HEX test: network blocked")
sys.addaudithook(guard)

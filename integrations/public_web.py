"""Public text pages use the same pinned TLS connection and address checks as pictures."""
from html.parser import HTMLParser
import time
from urllib.parse import urljoin

from . import pictures


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip, self.parts = False, []

    def handle_starttag(self, tag, attrs):
        if tag in ('script','style'):
            self.skip = True

    def handle_endtag(self, tag):
        if tag in ('script','style'):
            self.skip = False

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def page(url):
    until = time.monotonic()+20
    limit = 512*1024
    for _ in range(pictures.REDIRECTS+1):
        host, path = pictures.target(url)
        address = pictures.public_addresses(host)[0]
        left = until-time.monotonic()
        if left <= 0:
            break
        status, location, body = pictures.exchange(host,address,path,left/4,'text/html,text/plain',limit)
        if status in (301,302,303,307,308) and location:
            url = urljoin(url,location)
            continue
        if status != 200 or len(body)>limit:
            break
        parser = Text()
        parser.feed(body.decode('utf-8'))
        parser.close()
        return ' '.join(' '.join(parser.parts).split())
    raise ValueError('HTTPS')

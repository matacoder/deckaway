"""Opening a connected computer's own panel straight from a gateway's page, without its password.

A page served over https cannot talk to a computer's plain address from inside (browsers forbid it), but it may
open that address as a page of its own. The gateway, already signed in to the computer, asks it for a link
that signs a browser in once: the secret rides in the part of the address after `#`, which browsers never send
to a server or put in a Referer, is good for one use within a minute, and is taken out of the address bar and
history before it is spent.
"""
import hmac
import re
import secrets
import threading
import time

TTL = 60
MAX_PENDING = 8
TOKEN = r'[0-9a-f]{64}'

LAN = re.compile(r'(?:10|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d{1,5}\Z')

# No markup from outside and nothing to load: the page only hands the secret over and leaves. With `@<address>`
# after the secret (the computer's local network address) a browser that reaches that address continues there,
# so a panel pinned from that tab opens over the local network, not through Tailscale; the secret works on
# every address of the same panel.
PAGE = b"""<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer"><title>DeckAway</title>
<body style="background:#1c1c1e;color:#aaa;font:14px system-ui;padding:24px">Signing in\xe2\x80\xa6
<script>
const [token,lan]=location.hash.slice(1).split("@");history.replaceState(null,"","/direct");
const login=()=>fetch("/api/direct_login",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({token})})
  .then(answer=>location.replace(answer.ok?"/":"/login"),()=>location.replace("/login"));
if(!lan||lan===location.host||!/^[0-9.]+:[0-9]+$/.test(lan))login();
else{
  const stop=new AbortController();setTimeout(()=>stop.abort(),1500);
  fetch("http://"+lan+"/api/hello",{mode:"no-cors",signal:stop.signal})
    .then(()=>location.replace("http://"+lan+"/direct#"+token),login);
}
</script>"""


def headers(lan=None):
    """The page may ask only its own panel, and its local network address when it has one."""
    extra = f' http://{lan}' if isinstance(lan, str) and LAN.fullmatch(lan) else ''
    return (('Content-Type', 'text/html; charset=utf-8'), ('Cache-Control', 'no-store'), ('Referrer-Policy', 'no-referrer'),
            ('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY'),
            ('Content-Security-Policy', f"default-src 'none'; script-src 'unsafe-inline'; connect-src 'self'{extra}; "
                                        "style-src 'unsafe-inline'; frame-ancestors 'none'"))


HEADERS = headers()


class Links:
    """Secrets waiting to be spent, in memory only: a restart of the panel voids them."""
    def __init__(self, clock=time.time):
        self.clock, self.lock, self.pending = clock, threading.Lock(), {}

    def create(self):
        with self.lock:
            now = self.clock()
            for old in [token for token, expires in self.pending.items() if expires < now]:
                del self.pending[old]
            while len(self.pending) >= MAX_PENDING:
                del self.pending[min(self.pending, key=self.pending.get)]
            token = secrets.token_hex(32)
            self.pending[token] = now + TTL
        return token

    def redeem(self, token):
        """True once for a secret that was made here less than a minute ago."""
        if not isinstance(token, str):
            return False
        with self.lock:
            found = next((known for known in self.pending if hmac.compare_digest(known.encode(), token.encode('utf-8', 'replace'))), None)
            return found is not None and self.pending.pop(found) >= self.clock()

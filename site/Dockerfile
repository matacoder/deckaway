# The public site of DeckAway (deckaway.mtkv.ru), built by Dokploy from this folder.
FROM nginx:1.29-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html icon-192.png icon-512.png apple-touch-icon.png denis.jpg mtkv-192.png /usr/share/nginx/html/
COPY shots/ /usr/share/nginx/html/shots/
HEALTHCHECK --interval=30s --timeout=3s CMD wget -q --spider http://127.0.0.1/healthz || exit 1

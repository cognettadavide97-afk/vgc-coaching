"""Istanza condivisa del rate limiter.

Vive in un modulo a sé, e non in `main.py`, per evitare un import
circolare: i router hanno bisogno del limiter e `main.py` importa i router.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

# Il conteggio è per indirizzo IP: il limite applicato agli endpoint
# (@limiter.limit("5/minute")) vale per chiamante, non globalmente.
# In produzione l'IP del chiamante è quello vero solo grazie al
# ProxyHeadersMiddleware registrato in main.py: senza, get_remote_address
# restituisce l'IP del proxy di Railway e il limite conta i suoi sportelli
# (voce 48, pezzo 7.2a; tests/test_proxy.py).
limiter = Limiter(key_func=get_remote_address)

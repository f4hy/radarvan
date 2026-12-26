"""Print a new VAPID_PRIVATE_KEY, the key that signs push notifications."""
# Run: uv run python scripts/new_vapid_key.py

from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid.utils import b64urlencode, num_to_bytes

if __name__ == "__main__":
    key = ec.generate_private_key(ec.SECP256R1())
    print(b64urlencode(num_to_bytes(key.private_numbers().private_value, 32)))

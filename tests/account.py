"""Writes a made-up ChatGPT sign-in for Codex, which only pretend.py takes.

    python3 account.py FILE"""

import base64
import json
import sys
import time


def part(data):
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")


def write(file):
    token = part({"alg": "none", "typ": "JWT"}) + "." + part({
        "email": "nobody@example.org", "exp": 1900000000, "https://api.openai.com/auth": {
            "chatgpt_plan_type": "plus", "chatgpt_account_id": "acc-test",
            "chatgpt_user_id": "user-test"}}) + ".good"
    with open(file, "w") as f:
        json.dump({"auth_mode": "chatgpt", "OPENAI_API_KEY": None, "tokens": {
            "id_token": token, "access_token": token, "refresh_token": "made-up",
            "account_id": "acc-test"}, "last_refresh": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, f)


if __name__ == "__main__":
    write(sys.argv[1])

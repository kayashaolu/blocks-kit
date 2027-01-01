"""A few events of each kind in the live system."""
import json
import sys
import urllib.request


def post(base, path, body):
    request = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "demo"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


base = sys.argv[1]
for name, words in [("harbour", "boats in the harbour at dusk"), ("kitten", "a small grey cat asleep"), ("hill", "snow on a green hill")]:
    post(base, "/photos", {"id": name, "words": words})
print(post(base, "/search", {"words": "grey cat"})["found"][0]["item_id"])
post(base, "/search", {"words": "boats"})
post(base, "/print", {"id": "kitten"})

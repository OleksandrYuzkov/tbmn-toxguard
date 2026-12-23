AUTHOR = "0x" + "ab" * 20


def create(client, text="hello world", author=AUTHOR):
    r = client.post("/api/posts", json={"text": text, "author": author})
    assert r.status_code == 201, r.text
    return r.json()


def linked(client, fake, post_id, text="hello world", author=AUTHOR):
    rec = create(client, text, author)
    fake.add(post_id, author, rec["contentHash"])
    r = client.post(f"/api/posts/{rec['id']}/link", json={"postId": post_id, "txHash": "0x" + "ef" * 32})
    assert r.status_code == 200, r.text
    return rec

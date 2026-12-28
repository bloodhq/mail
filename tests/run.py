#!/usr/bin/env python3
"""Sends messages with a separate Blood program that uses this package by address and commit, to SMTP servers that this
script starts on 127.0.0.1 and to a stand-in for sendmail. Python's `email` package reads what arrives.

It tests the last commit, not uncommitted changes. It needs Python 3.8, git and openssl, and Blood at ~/.blood/bin/blood
or in $BLOOD. No message leaves this computer.

  python3 tests/run.py [--keep] [-k TEXT] [--url URL]
"""
import argparse, base64, concurrent.futures, email, email.policy, email.utils, json, os, re, shutil, socket, ssl, stat
import subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BLOOD = os.environ.get("BLOOD") or os.path.expanduser("~/.blood/bin/blood")
USER, PASSWORD = "ann", "sécret pass"


class Smtp:
    """One SMTP server. `refuse` has answers to give in place of the usual ones, by command (GREETING and END too, END
    being the end of the message); None as an answer means silence, and "" closes the connection."""
    def __init__(self, tls=None, context=None, offers=("8BITMIME", "AUTH PLAIN LOGIN"), refuse={}, refuse_to={}, questions=("Username:", "Password:"), slow=0, inject=b""):
        self.__dict__.update(tls=tls, context=context, offers=offers, refuse=refuse, refuse_to=refuse_to, questions=questions, slow=slow, inject=inject)
        self.lines, self.mails, self.logins, self.secure, self.connections = [], [], [], [], 0
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try: c, _ = self.socket.accept()
            except OSError: return
            self.connections += 1
            threading.Thread(target=self.guard, args=(c,), daemon=True).start()

    def guard(self, c):
        c.settimeout(20)
        try: self.talk(c)
        except (OSError, ssl.SSLError, StopIteration): pass
        finally: c.close()

    def talk(self, c):
        secure = False
        def upgrade(c):
            s = self.context.wrap_socket(c, server_side=True)
            return s, s.makefile("rb")
        def say(text):
            if text is None: time.sleep(15); raise StopIteration
            if text == "": raise StopIteration
            data = text.encode() + b"\r\n"
            if self.slow:
                for i in range(len(data)): c.sendall(data[i:i + 1]); time.sleep(self.slow)
            else: c.sendall(data)
        def line():
            got = f.readline()
            if not got: raise StopIteration
            return got
        if self.tls == "implicit": c, f = upgrade(c); secure = True
        else: f = c.makefile("rb")
        say(self.refuse.get("GREETING", "220 ready"))
        sender, to = None, []
        while True:
            text = line().decode("utf-8", "replace")
            assert text.endswith("\r\n"), text
            text = text[:-2]
            word = re.split("[ :]", text)[0].upper()
            self.lines.append(text); self.secure.append(secure)
            if word in self.refuse: say(self.refuse[word]); continue
            if word == "EHLO":
                offers = [*self.offers, *(["STARTTLS"] if self.tls == "starttls" and not secure else [])]
                rows = ["mail.test", *offers]
                say("\r\n".join(f"250{' ' if i == len(rows) - 1 else '-'}{r}" for i, r in enumerate(rows)))
            elif word == "STARTTLS":
                c.sendall(b"220 go on\r\n" + self.inject)
                c, f = upgrade(c); secure = True
            elif text.upper() == "AUTH LOGIN":
                answers = []
                for q in self.questions:
                    say("334 " + base64.b64encode(q.encode()).decode())
                    answers.append(line().decode().strip())
                    if answers[-1] == "*": break
                if answers[-1] == "*": say("501 cancelled"); continue
                self.logins.append(tuple(base64.b64decode(a).decode() for a in answers))
                say("235 ok" if self.logins[-1] == (USER, PASSWORD) else "535 no")
            elif word == "AUTH":
                self.logins.append(tuple(base64.b64decode(text.split(" ")[2]).decode().split("\0")[1:]))
                say("235 ok" if self.logins[-1] == (USER, PASSWORD) else "535 5.7.8 wrong password")
            elif word == "MAIL": sender, to = re.search("<(.*)>", text)[1], []; say("250 ok")
            elif word == "RCPT":
                who = re.search("<(.*)>", text)[1]
                if who in self.refuse_to: say(self.refuse_to[who]); continue
                to.append(who); say("250 ok")
            elif word == "DATA":
                say("354 go on")
                rows = []
                while (row := line()) != b".\r\n": rows.append(row[1:] if row.startswith(b".") else row)
                if "END" in self.refuse: say(self.refuse["END"]); continue
                self.mails.append({"from": sender, "to": to, "raw": b"".join(rows)})
                say("250 kept")
            elif word == "QUIT": say("221 bye"); return
            elif word == "HELO": say("250 mail.test")
            else: say("500 what?")


def person(address, name=""): return {"name": name, "address": address}


ANN, BOB = person("ann@example.com", "Ann"), person("bob@example.com", "Bob")
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def case(**more):
    c = dict(sendmail="", host="127.0.0.1", port=1, tls="never", user="", password="", auth="plain", local_name="", seconds=15, roots="",
             to=[BOB], cc=[], bcc=[], subject="Hello", html="<p>Hello <b>you</b></p>", text="", headers=[], files=[])
    c["from"] = ANN
    c.update(more)
    return c


def file(name, data, inline=False, kind="", id=""): return {"name": name, "data": base64.b64encode(data).decode(), "inline": inline, "kind": kind, "id": id}


TESTS = []
def test(f): TESTS.append(f); return f


class World:
    """What a test gets: servers, certificates and `send`, which returns what the program said."""
    def __init__(self, root, program): self.root, self.program = root, program

    def context(self, name):
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        c.load_cert_chain(f"{self.root}/{name}.pem", f"{self.root}/{name}.key")
        return c

    def send(self, *cases):
        fd, path = tempfile.mkstemp(suffix=".json", dir=self.root)
        with os.fdopen(fd, "w") as f: json.dump(cases, f)
        start = time.monotonic()
        r = subprocess.run([self.program, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=50)
        self.took = time.monotonic() - start
        assert r.returncode == 0, r.stderr.decode()
        said = r.stdout.decode().splitlines()
        assert len(said) == len(cases), said
        return said[0] if len(said) == 1 else said

    @property
    def ca(self): return f"{self.root}/ca.pem"


def read(raw):
    """The message as Python reads it, which has to find nothing wrong in it."""
    assert all(b < 128 for b in raw), "the message has more than ASCII"
    assert all(len(r) <= 998 for r in raw.split(b"\r\n")), "a line is too long"
    assert b"\n" not in raw.replace(b"\r\n", b"") and b"\r" not in raw.replace(b"\r\n", b""), "a bare CR or LF"
    m = email.message_from_bytes(raw, policy=email.policy.default)
    for p in m.walk(): assert not p.defects, p.defects
    for name in ("From", "To", "CC", "Subject", "Date"):
        if m[name] is not None: assert not m[name].defects, (name, m[name].defects)
    return m


def names(header): return [(a.display_name, a.addr_spec) for a in header.addresses]
def part(m, kind): return m.get_body((kind,)).get_content().replace("\r\n", "\n")


@test
def plain_message(w):
    s = Smtp()
    assert w.send(case(port=s.port)) == "ok"
    [got] = s.mails
    m = read(got["raw"])
    assert got["from"] == "ann@example.com" and got["to"] == ["bob@example.com"]
    assert names(m["From"]) == [("Ann", "ann@example.com")] and names(m["To"]) == [("Bob", "bob@example.com")] and m["Subject"] == "Hello"
    assert part(m, "html") == "<p>Hello <b>you</b></p>" and part(m, "plain") == "Hello you"
    assert abs(email.utils.parsedate_to_datetime(m["Date"]).timestamp() - time.time()) < 60
    assert re.fullmatch(r"<\w{15}@example\.com>", m["Message-ID"])
    assert s.lines[0] == "EHLO localhost" and s.lines[-1] == "QUIT"

@test
def names_and_text_that_are_not_ascii(w):
    s = Smtp()
    people = [person("a@example.com", "Ünï Çode"), person("b@example.com", "日本, 太郎"), person("c@example.com", 'Ann "Q" O\'Neil'), person("d@example.com", "é" * 90)]
    text = "日本語 🎉 é\n.\n..dot\nspace \n=3D\n"
    assert w.send(case(port=s.port, **{"from": person("s@example.com", "Çelik, Ann")}, to=people, cc=people[:2], subject="日本語" * 40 + " 🎉", html="", text=text, headers=[{"name": "X-Note", "value": "é = ? _"}])) == "ok"
    m = read(s.mails[0]["raw"])
    want = [(p["name"], p["address"]) for p in people]
    assert names(m["From"]) == [("Çelik, Ann", "s@example.com")], names(m["From"])
    assert names(m["To"]) == want, names(m["To"])
    assert names(m["CC"]) == want[:2]
    assert m["Subject"] == "日本語" * 40 + " 🎉" and m["X-Note"] == "é = ? _"
    assert part(m, "plain") == text

@test
def names_with_signs(w):
    s = Smtp()
    assert w.send(case(port=s.port, **{"from": person("s@example.com", "evil@example.org, Boss <x>")}, to=[person("a@example.com", "Lee, Ann <b@example.org>")])) == "ok"
    m = read(s.mails[0]["raw"])
    assert names(m["From"]) == [("evil@example.org, Boss <x>", "s@example.com")] and names(m["To"]) == [("Lee, Ann <b@example.org>", "a@example.com")]

@test
def recipients_and_bcc(w):
    s = Smtp()
    many = [person(f"p{i}@example.com", f"Person {i}") for i in range(120)]
    assert w.send(case(port=s.port, to=many, cc=[person("cc@example.com")], bcc=[person("hidden@example.com", "Secret")])) == "ok"
    [got] = s.mails
    assert got["to"] == [p["address"] for p in many] + ["cc@example.com", "hidden@example.com"]
    m = read(got["raw"])
    assert len(names(m["To"])) == 120 and names(m["CC"]) == [("", "cc@example.com")] and m["Bcc"] is None
    assert b"hidden" not in got["raw"] and b"Secret" not in got["raw"]

@test
def files_and_inline_images(w):
    s = Smtp()
    data = bytes(range(256)) * 300
    files = [file("logo.png", PNG, True, "image/png"), file("numbers.bin", data), file("Bericht für 日本 (1).txt", b"text", kind="text/plain"), file("with id.png", PNG, True, "image/png", "id1@example.com"), file('a "q" ; b.txt', b""), file("ü" * 120 + ".txt", b"x")]
    assert w.send(case(port=s.port, html='<img src="cid:logo.png"><img src="cid:id1@example.com">', files=files)) == "ok"
    m = read(s.mails[0]["raw"])
    got = [p for p in m.walk() if p.get_filename()]
    assert [p.get_filename() for p in got] == [f["name"] for f in files], [p.get_filename() for p in got]
    assert [p.get_payload(decode=True) for p in got] == [base64.b64decode(f["data"]) for f in files]
    assert [p.get_content_type() for p in got] == ["image/png", "application/octet-stream", "text/plain", "image/png", "application/octet-stream", "application/octet-stream"]
    assert [p.get_content_disposition() for p in got] == ["inline", "attachment", "attachment", "inline", "attachment", "attachment"]
    assert got[0]["Content-ID"] == "<logo.png>" and got[3]["Content-ID"] == "<id1@example.com>"

@test
def only_files(w):
    s = Smtp()
    assert w.send(case(port=s.port, html="", files=[file("a.txt", b"one"), file("b.txt", b"two")])) == "ok"
    assert [p.get_payload(decode=True) for p in read(s.mails[0]["raw"]).walk() if p.get_filename()] == [b"one", b"two"]

@test
def long_lines(w):
    s = Smtp()
    text, subject = "x" * 5000 + "\n" + "é" * 3000 + "\n" + "word " * 2000, "word " * 400 + "end"
    assert w.send(case(port=s.port, html="<p>" + "y" * 4000, text=text, subject=subject, headers=[{"name": "X-Long", "value": "z" * 3000}]), case(port=s.port, subject="s" * 3000)) == ["ok", "ok"]
    m = read(s.mails[0]["raw"])
    assert part(m, "plain") == text and part(m, "html") == "<p>" + "y" * 4000 and m["Subject"] == subject and m["X-Long"] == "z" * 3000
    assert read(s.mails[1]["raw"])["Subject"] == "s" * 3000

@test
def line_breaks_in_headers(w):
    s = Smtp()
    for bad in ("\r\n", "\n", "\r", "\r\n\r\n"):
        t = bad + "Bcc: x@evil.test"
        assert w.send(case(port=s.port, **{"from": person("ann@example.com", "Ann" + t)}, to=[person("bob@example.com", "Bob" + t)], subject="Hi" + t, headers=[{"name": "X-A", "value": "v" + t}], files=[file("a" + t, b"1", kind="text/plain" + t, id="i" + t)])) == "ok"
        got = s.mails.pop()
        m = read(got["raw"])
        assert got["to"] == ["bob@example.com"] and m["Bcc"] is None and m["Subject"] == "HiBcc: x@evil.test"
        assert set(m.keys()) == {"From", "MIME-Version", "Date", "Subject", "To", "X-A", "Message-ID", "Content-Type"}, m.keys()
        assert all(p["Bcc"] is None for p in m.walk())

@test
def commands_in_addresses(w):
    s = Smtp()
    bad = ["a@b.c\r\nDATA", "a@b.c\nRCPT TO:<x@evil.test>", "a@b.c\rDATA", "a@b.c> NOTIFY=NEVER", "a@b.c, x@evil.test", "a b@c.d", "", "a", "a\0@b.c"]
    said = w.send(*[case(port=s.port, to=[person(a)]) for a in bad], *[case(port=s.port, cc=[person(a)]) for a in bad], *[case(port=s.port, bcc=[person(a)]) for a in bad], *[case(port=s.port, **{"from": person(a)}) for a in bad if a],
                  case(port=s.port, to=[]), case(port=s.port, headers=[{"name": "X: y\r\nBcc", "value": "x@evil.test"}]), case(port=s.port, headers=[{"name": "Bcc", "value": "x@evil.test"}]))
    assert all(a.startswith("failed: ") for a in said), said
    assert s.connections == 0
    assert w.send(case(port=s.port, local_name="a\r\nMAIL FROM:<x@evil.test>")).startswith("failed: ") and s.lines == ["QUIT"], s.lines

@test
def starttls_and_login(w):
    for auth in ("plain", "login"):
        s = Smtp("starttls", w.context("good"))
        assert w.send(case(host="localhost", port=s.port, tls="required", roots=w.ca, user=USER, password=PASSWORD, auth=auth, local_name="my.example.com")) == "ok"
        assert s.lines[:3] == ["EHLO my.example.com", "STARTTLS", "EHLO my.example.com"] and s.logins == [(USER, PASSWORD)]
        assert all(s.secure[2:]) and len(s.mails) == 1
        read(s.mails[0]["raw"])

@test
def tls_from_the_start(w):
    s = Smtp("implicit", w.context("good"))
    data = os.urandom(3_000_000)
    assert w.send(case(host="localhost", port=s.port, tls="implicit", roots=w.ca, user=USER, password=PASSWORD, files=[file("big.bin", data)])) == "ok"
    assert all(s.secure) and s.logins == [(USER, PASSWORD)]
    assert [p.get_payload(decode=True) for p in read(s.mails[0]["raw"]).walk() if p.get_filename()] == [data]

@test
def tls_when_offered(w):
    s, t = Smtp("starttls", w.context("good")), Smtp()
    assert w.send(case(host="localhost", port=s.port, tls="if offered", roots=w.ca), case(host="localhost", port=t.port, tls="if offered", roots=w.ca)) == ["ok", "ok"]
    assert all(s.secure[2:]) and len(s.mails) == 1 and len(t.mails) == 1

@test
def certificates_that_are_not_good(w):
    for name, roots in (("other", w.ca), ("old", w.ca), ("good", "")):
        for mode in ("starttls", "implicit"):
            s = Smtp(mode, w.context(name))
            said = w.send(case(host="localhost", port=s.port, tls="implicit" if mode == "implicit" else "if offered", roots=roots, user=USER, password=PASSWORD))
            assert said.startswith("failed: tls: failed to verify certificate"), (name, said)
            assert not s.logins and not s.mails

@test
def no_starttls_offer(w):
    s = Smtp()
    assert w.send(case(host="localhost", port=s.port, tls="required", user=USER, password=PASSWORD)) == "failed: the server doesn't offer STARTTLS"
    assert s.lines == ["EHLO localhost", "QUIT"]

@test
def text_after_the_starttls_answer(w):
    s = Smtp("starttls", w.context("good"), inject=b"250 AUTH PLAIN\r\n")
    w.send(case(host="localhost", port=s.port, tls="required", roots=w.ca, user=USER, password=PASSWORD))
    assert all(secure for line, secure in zip(s.lines, s.secure) if line.split(" ")[0] in ("AUTH", "MAIL", "DATA"))

@test
def password_without_tls(w):
    # Other spellings of this computer's address stand for another computer: the package only knows three names for it.
    s = Smtp()
    assert w.send(case(port=s.port, user=USER, password=PASSWORD)) == "ok" and s.logins == [(USER, PASSWORD)]
    for mode in ("never", "if offered"):
        s = Smtp()
        said = w.send(case(host="0:0:0:0:0:ffff:7f00:1", port=s.port, tls=mode, user=USER, password=PASSWORD), case(host="127.0.0.2", port=s.port, tls=mode, user=USER, password=PASSWORD, seconds=3))
        assert all(a.startswith("failed: ") for a in said), said
        assert not s.logins and not s.mails and not any(l.startswith("AUTH") for l in s.lines), s.lines
        assert said[0] == "failed: unencrypted connection", said

@test
def wrong_passwords(w):
    for auth, answer in (("plain", '535 "5.7.8 wrong password"'), ("login", '535 "no"')):
        s = Smtp()
        assert w.send(case(port=s.port, user=USER, password="wrong", auth=auth)) == "failed: " + answer
        assert not s.mails and s.lines[-2:] == ["*", "QUIT"]
    s = Smtp(questions=("Who?", "Password:"))
    assert w.send(case(port=s.port, user=USER, password=PASSWORD, auth="login")) == "failed: unexpected server challenge" and not s.mails
    s = Smtp(refuse={"AUTH": "334 bm8="})
    assert w.send(case(port=s.port, user=USER, password=PASSWORD)) == "failed: unexpected server challenge" and not s.mails

@test
def refusals(w):
    for refuse, want in (({"GREETING": "554 go away"}, '554 "go away"'), ({"MAIL": "550-two\r\n550 lines"}, '550 "two\\nlines"'), ({"RCPT": "550 nobody here"}, '550 "nobody here"'), ({"DATA": "554 no"}, '554 "no"'),
                         ({"END": "552 too big"}, '552 "too big"'), ({"RCPT": "x"}, 'short response: "x"'), ({"EHLO": "502 what?", "HELO": "502 no"}, '502 "no"'), ({"GREETING": ""}, "EOF"), ({"END": ""}, "EOF"), ({"MAIL": "250" + "x" * 70000}, "the server's answer is too long")):
        s = Smtp(refuse=refuse)
        assert (got := w.send(case(port=s.port))) == "failed: " + want, (refuse, got)
        assert not s.mails
    s = Smtp(refuse={"EHLO": "502 what?"})
    assert w.send(case(port=s.port)) == "ok" and s.lines[1] == "HELO localhost"
    # One refused recipient stops the whole message.
    s = Smtp(refuse_to={"b@example.com": "550 no b"})
    assert w.send(case(port=s.port, to=[person("a@example.com"), person("b@example.com"), person("c@example.com")])) == 'failed: 550 "no b"' and not s.mails
    closed = Smtp(); closed.socket.close()
    assert "connection refused" in w.send(case(port=closed.port))
    assert "no such host" in w.send(case(host="nobody.invalid", seconds=5))

@test
def times(w):
    def late(server, **more):
        said = w.send(case(port=server.port, seconds=2, **more))
        assert said == "failed: i/o timeout" and 1.9 < w.took < 6, (said, w.took)
    for word in ("GREETING", "MAIL", "END"): late(Smtp(refuse={word: None}))
    late(Smtp(slow=0.3))
    # A server that never answers the TLS hello.
    late(Smtp(refuse={"GREETING": None}), tls="implicit", host="localhost")

@test
def goodbye_that_never_comes(w):
    s = Smtp(refuse={"QUIT": None})
    assert w.send(case(port=s.port, seconds=30)) == "ok" and len(s.mails) == 1 and w.took < 9, w.took

@test
def sendmail(w):
    folder = tempfile.mkdtemp(dir=w.root)
    def program(name, body):
        path = f"{folder}/{name}"
        with open(path, "w") as f: f.write(f"#!{sys.executable}\nimport json, sys, time\n{body}\n")
        os.chmod(path, 0o755)
        return path
    good = program("good", f"json.dump([sys.argv[1:], sys.stdin.buffer.read().decode('latin-1')], open({folder + '/out'!r}, 'w'))")
    text = "one\n.\n\nzwölf " + "x" * 3000 + "\n"
    assert w.send(case(sendmail=good, to=[BOB, person("-oQ/tmp@example.com")], cc=[person("cc@example.com")], bcc=[person("hidden@example.com")], html="<p>é</p>", text=text, files=[file("a.bin", PNG)], subject="Hi\nBcc: x@evil.test")) == "ok"
    args, raw = json.load(open(folder + "/out"))
    assert args == ["-i", "--", "bob@example.com", "-oQ/tmp@example.com", "cc@example.com", "hidden@example.com"], args
    assert "\r" not in raw and "hidden" not in raw
    m = read(raw.encode("latin-1").replace(b"\n", b"\r\n"))
    assert part(m, "plain") == text and part(m, "html") == "<p>é</p>" and m["Bcc"] is None and [p.get_payload(decode=True) for p in m.walk() if p.get_filename()] == [PNG]
    assert w.send(case(sendmail=program("bad", "sys.stdin.read(); sys.exit(75)"))) == "failed: exit status 75"
    assert w.send(case(sendmail=program("deaf", "sys.exit(0)"), files=[file("big", b"x" * 3_000_000)])).startswith("failed: ")
    for body in ("time.sleep(15)", "sys.stdin.read(); time.sleep(15)"):
        said = w.send(case(sendmail=program("slow", body), seconds=2, files=[file("big", b"x" * 1_000_000)]))
        assert said.startswith("failed: ") and w.took < 6, (said, w.took)
    assert w.send(case(sendmail=folder + "/none")).startswith("failed: can't start")


def certificates(root):
    def run(*args): subprocess.run(["openssl", *args], check=True, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
    key = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]
    run("req", "-x509", *key, "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=mail test CA", "-days", "2", "-addext", "keyUsage=critical,keyCertSign")
    for name, host, dates in (("good", "localhost", ["-days", "2"]), ("other", "other.test", ["-days", "2"]), ("old", "localhost", ["-not_before", "20240101000000Z", "-not_after", "20240201000000Z"])):
        with open(f"{root}/{name}.ext", "w") as f: f.write(f"subjectAltName=DNS:{host}\nextendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature\nbasicConstraints=critical,CA:FALSE\n")
        run("req", *key, "-keyout", f"{name}.key", "-out", f"{name}.csr", "-subj", f"/CN={host}")
        run("x509", "-req", "-in", f"{name}.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-out", f"{name}.pem", "-extfile", f"{name}.ext", *dates)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keep", action="store_true", help="leave the temporary folder"); ap.add_argument("-k", default="", help="only tests with this in their name")
    ap.add_argument("--url", default="", help="where to get the package, such as its address on GitHub")
    a = ap.parse_args()
    git = lambda *args: subprocess.run(["git", "-C", REPO, *args], check=True, stdout=subprocess.PIPE, timeout=20).stdout.decode().strip()
    commit = git("rev-parse", "HEAD")
    if git("status", "--porcelain", "--", "*.blood", "package.lock"): print("NOTE: uncommitted changes aren't tested")
    # This checkout, unless another address is given.
    url = a.url or "file://" + os.path.dirname(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    root = tempfile.mkdtemp(prefix="blood-mail-")
    wrong = 0
    try:
        project = f"{root}/consumer"
        shutil.copytree(f"{HERE}/consumer", project)
        with open(f"{project}/package.blood") as f: text = f.read()
        with open(f"{project}/package.blood", "w") as f: f.write(text.replace("URL", url).replace("COMMIT", commit))
        print(f"{time.strftime('%T')} building a program with {url} at {commit[:12]}, load {os.getloadavg()[0]:.0f}", flush=True)
        for args in (["pkg", "lock"], ["check"], ["build", "-o", f"{root}/program"]):
            r = subprocess.run([BLOOD, *args], cwd=project, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
            if r.returncode: print(r.stdout.decode()); sys.exit(f"blood {args[0]} failed")
            print(f"{time.strftime('%T')} blood {args[0]} done", flush=True)
        certificates(root)

        def one(f):
            start = time.monotonic()
            try: f(World(root, f"{root}/program")); why = ""
            except Exception as e: why = f"{type(e).__name__} at line {e.__traceback__.tb_next.tb_lineno if e.__traceback__.tb_next else '?'}: {str(e)[:1500]}"
            return f.__name__, why, time.monotonic() - start
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            chosen = [f for f in TESTS if a.k in f.__name__]
            for name, why, took in pool.map(one, chosen):
                wrong += why != ""
                print(f"{'FAILED' if why else 'ok    '} {name} {took:.1f}s {why}", flush=True)
        print(f"{len(chosen)} tests, {wrong} failed, load {os.getloadavg()[0]:.0f}")
    finally:
        if a.keep: print(root)
        else: shutil.rmtree(root, ignore_errors=True)
    sys.exit(wrong > 0 or not chosen)


if __name__ == "__main__": main()

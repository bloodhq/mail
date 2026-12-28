# mail

Builds MIME messages and sends them by SMTP or this computer's `sendmail`, for Blood 0.0.25.

STARTTLS and TLS go through Blood's own `tls` package, which is unaudited. Its authors say not to use it in production, and that covers logins and mail sent with this package over TLS.

## Install

Blood asks you to approve what the package's own dependencies may use. Add this to your `package.blood` first:

```blood
grants: [
    Grant { via: ["mail", "tls"], caps: [.Fs] }
    Grant { via: ["mail", "tls.io"], caps: [.Fs, .Net] }
]
```

Then install it from the command line or by hand.

### Command line

```bash
blood pkg add github:benallfree/blood-mail@v0.1.0 --name mail --caps Clock,Fs,Net,Process,Random
```

This adds the package to `package.blood` and records the exact commit in `package.lock`.

### By hand

Add this to `package.blood`, next to the `grants`:

```blood
deps: [
    Dep {
        name: "mail"
        source: .Git {
            url: "https://github.com/benallfree/blood-mail.git"
            tag: "v0.1.0"
        }
        caps: [.Clock, .Fs, .Net, .Process, .Random]
    }
]
```

Then run `blood pkg lock`.

## Use

```blood
let message = mail.Message {
    from: mail.Address { name: "Ann", address: "ann@example.com" }
    to: [mail.Address { address: "bob@example.com" }]
    subject: "Hello"
    html: "<p>Hello <b>Bob</b></p>"
}

let server = mail.Server {
    host: "smtp.example.com"
    user: "ann"
    password: std.os.env("SMTP_PASSWORD")?
}

provide { std.sys.Host, mail.Sender } {
    mail.Mailer.send(.Smtp(server), message)?
}
```

[tests/consumer](tests/consumer) is a whole program.

`Message` also has `text`, `cc`, `bcc`, `headers` and `files`. When `text` is empty it is made from `html`. A file is an `Attached` with a name, its data, its media type (`kind`) and an `id` for `cid:` links in the HTML. The package doesn't detect media types.

`Server` has:

| Field | Default | |
|---|---|---|
| `host`, `port` | port 587 | |
| `tls` | `.Required` | `.Required` fails without STARTTLS. `.IfOffered` uses STARTTLS when the server has it. `.Implicit` is TLS from the start, as on port 465. `.Never` is no TLS |
| `user`, `password` | empty | No login when both are empty |
| `auth` | `.Plain` | or `.Login` |
| `local_name` | `localhost` | This computer's name in EHLO |
| `seconds` | 60 | Time limit from the connection to the end |

`Route.Sendmail(mail.Sendmail {})` runs `/usr/sbin/sendmail` or `/usr/bin/sendmail`, or the program in `program`. The recipients are its arguments.

`send` fails with `Failed { message, io }`. `io` is the `std.sys.IoError` when a network operation failed. For tests, the layer `NoMail` sends nothing and `Outbox(channel)` keeps the messages. `Message.mime` returns a message as text, and `plain_text` and `without_tags` turn HTML into text.

## What it refuses

- `send` checks the message before it connects (`Message.problem`). It refuses addresses with line breaks, control characters, or characters that would end the address or start another one, header names that aren't valid, a `Bcc` header, and a message without recipients.
- Line breaks in names, subjects, header values and file names are removed.
- A password goes only over TLS, or to `localhost`, `127.0.0.1` or `::1` when the connection really stays on this computer.

## Limits

- TLS 1.3 only, because Blood's `tls` has nothing older.
- `.IfOffered` can't tell a server without STARTTLS from someone on the way who hides the offer. The message then goes unencrypted, without a login.
- One refused recipient stops the message for everyone.
- After a timeout or a lost connection at the end of a message, the server may still have accepted it.
- Looking up the host's name isn't in the time limit.
- Each message opens its own connection and is held in memory whole.
- An address with characters other than ASCII is sent as UTF-8 even to a server without SMTPUTF8, which may refuse it.
- `sendmail` chooses the envelope sender itself.
- There is no DKIM signing, OAuth login, or CRAM-MD5.

## Tests

```bash
blood test
```

```bash
python3 tests/run.py
```

The second builds [tests/consumer](tests/consumer) as a separate project that uses the last commit of this package. It sends messages to SMTP servers on 127.0.0.1 and to stand-ins for `sendmail`, and reads what arrives with Python's `email` package. It makes its own certificates with `openssl`. No message leaves the computer.

Results on 2026-12-28 on a Mac with macOS 27.2: 14 unit tests and 21 SMTP and `sendmail` tests pass. A message with a 6 MB file took 0.17 s without TLS and 0.28 s with TLS, one run each, with a load average of about 71. It hasn't been tried with a real mail server or a real `sendmail`.

## License

[MIT](LICENSE). The message format and the SMTP errors follow PocketBase and the Go package mailyak, also under the MIT License; see [NOTICE](NOTICE).

The code began in a Blood port of [PocketOne](https://github.com/pocketonehq/pocketone), at that port's commit `a1a4dc8e3635e2f38e599deb96f36cd738857952`.

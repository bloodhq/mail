# Differences from BloodBase's copy

BloodBase's copy is `src/mail.blood` and `src/smtp.blood` at commit `a1a4dc8`.

## Interface

- The namespace is `mail`.
- `Mailer.send(settings, message, seconds)` is `Mailer.send(route, message)`. The time limit is in the route.
- `Message.mime` can fail, when there are no random numbers.
- `Attached` has `kind`, the media type, and `id`, the Content-ID. The package doesn't use `mimetype`: a package with a dependency at a `file://` address makes each project that uses it set `BLOOD_PKG_ALLOW_LOCAL`. An empty `kind` is `application/octet-stream`.
- `Message.for_sendmail` is gone. `Message.problem` is new. `Message.header` is public.

## PocketBase's settings

| Setting | Here |
|---|---|
| `enabled: false` | `Route.Sendmail(Sendmail { seconds })` |
| `enabled: true` | `Route.Smtp(Server { ... })` |
| `host`, `username`, `password` | `host`, `user`, `password` |
| `port` | `port`, a `u16`. BloodBase has to refuse numbers outside 1 to 65535 |
| `tls: true` | `tls: .Implicit` |
| `tls: false` | `tls: .IfOffered` (the default here is `.Required`) |
| `authMethod: "LOGIN"` | `auth: .Login` |
| `authMethod: "PLAIN"` or empty | `auth: .Plain` |
| `localName` | `local_name` |
| the `seconds` argument | `seconds` |

For the media types that BloodBase has now, set `kind: mimetype.detect(data).name` on each file.

## What is sent

- `sendmail` gets the whole MIME message with LF line ends, and the recipients as arguments after `-i --`. Before, it got the HTML or the text alone, without files, and read the recipients from the headers with `-t`.
- A sender's name with any of `"(),.:;<>@[]\` is quoted. Before, a comma in it made two addresses.
- File names with other characters than ASCII, or over 200 bytes, are in the form of RFC 2231. Before, they were raw UTF-8.
- Headers over 998 characters go on in more lines, and words over 900 characters are encoded.
- A lone CR is removed from headers, as CRLF and LF were. Characters that a header's name can't have are removed.
- A Content-ID has spaces, `<`, `>` and characters other than ASCII as `%20` and so on.
- A sender address with more than one `@` gets a Message-ID.

## Sending

- `send` refuses what `Message.problem` finds before it connects. Before, the server's answer was the error.
- The time limit covers all addresses of a host together, and then the conversation. Before, each address had the full time.
- After a message the server has at most 5 seconds to answer QUIT.
- With LOGIN, a question other than `Username:` and `Password:` is the error `unexpected server challenge`. Before, as in Go, the message went on without a login.
- A password without TLS needs one of the three local names, as before, and a connection to a loopback address.

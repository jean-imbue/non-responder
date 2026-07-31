# Non-Responder

Manage a list of people whose Slack DMs and emails get an automatic non-response, and log every reply sent

Non-Responder is a standing reply desk: you add specific people, and whenever
one of them DMs you on Slack or emails you, the app sends a single flat reply
("Thanks, noted."), archives their message so it never reaches your inbox, and
records the deflection. Only people you explicitly add are ever touched;
everyone else reaches you normally. It runs as a small web dashboard where you
manage the list, edit the standing reply, and read a log of every deflection.

## Screenshot

![Non-Responder dashboard](screenshots/dashboard.png)

The dashboard: on the left, the list of watched people (added by name, Slack
@handle, or email); in the center, the one flat reply that everyone on the list
receives ("Thanks, noted."); on the right, the log of recent deflections, each
showing an excerpt of the incoming message, the reply that was sent, and a link
back to the original. The people shown are fictional sample data.

This repository is a published **minds inspiration**: a clean, bootable
snapshot of the apps and features a mind built, ready to adapt into your own.
It is NOT the generic workspace template -- it is this specific project.

## Use it

- **Create a new mind from it:** point a new minds workspace at this repo's
  URL. On first boot the mind reads the inspiration and helps you connect your
  own accounts and adapt it.
- **Bring it into an existing mind:** run `/use-inspiration <this repo's URL>`.

## What's inside

- **Non-Responder** -- [`inspiration-non-responder.md`](inspiration-non-responder.md) (published now)

Each `inspiration-<slug>.md` is the full manifest for that inspiration: what
it is, how it works, the prerequisites it needs, and how to adapt it.

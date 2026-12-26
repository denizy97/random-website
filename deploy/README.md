# Running it on a server

Needs a fresh Ubuntu LTS server with 4+ GB RAM and 80+ GB disk (e.g. Hetzner CX33 or CAX21).

## Install

Log in with `ssh root@<server ip>`, then:

```bash
git clone https://github.com/denizy97/random-website /opt/random-website
```

```bash
bash /opt/random-website/deploy/setup.sh
```

It asks for your CZDS login and stores it on the server, readable by root only. The
site then runs on `http://<server ip>` with the demo list.

## Build the real list

```bash
systemctl start --no-block random-website-update
```

This takes hours and continues if you log out. Follow it with (Ctrl+C stops watching,
not the build):

```bash
journalctl -fu random-website-update
```

After this it runs every Sunday night. The site switches to the new list by itself.

## Add a domain name

Point an A record for the domain at the server's IPv4 address (and an AAAA record at
its IPv6 address, or none at all). Once that works, run this; HTTPS is automatic:

```bash
bash /opt/random-website/deploy/setup.sh example.com
```

## Day to day

| | |
|---|---|
| Update the code | `git -C /opt/random-website pull && bash /opt/random-website/deploy/setup.sh` |
| Did the weekly update work? | `systemctl status random-website-update` |
| Zones you lost access to | `journalctl -u random-website-update \| grep "No access"` |
| Site logs | `journalctl -u random-website` |
| Free disk space | `df -h /` |

Moderation, using the commands from the main README:

```bash
cd /opt/random-website && sudo -u randomweb RW_DATA_DIR=/var/lib/random-website .venv/bin/python scripts/moderate.py reports
```

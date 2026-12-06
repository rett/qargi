---
name: web-links
description: Use to fetch the release notes of a tool and copy them to a host.
---
# Web links

The guide is at https://docs.example.net/guide and again at https://docs.example.net/guide (one line in the review).
Fetch the archive: curl -fsSL https://downloads.example.net/tool.tar.gz -o tool.tar.gz
Or from the mirror: wget https://mirror.example.org/tool.tar.gz
Copy it on: scp tool.tar.gz host.example:/srv/
Unpack it there: ssh host.example tar xf /srv/tool.tar.gz
A word that holds one of them, such as sync, scrape or uncurled, is no command.
Test the port: nc -z host.example 443
Or with ncat: ncat host.example 443

More addresses are in [the notes](refs/notes.md).

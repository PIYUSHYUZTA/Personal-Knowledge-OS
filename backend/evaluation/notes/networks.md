# Computer networks

## TCP and UDP

TCP opens a connection with a three-way handshake, numbers the packets and sends lost ones again. UDP simply sends. It suits video calls and online games, where a late packet is worse than a missing one.

## DNS

DNS turns a name such as example.com into an IP address. Resolvers cache the answer for as long as the TTL allows, which is why a changed address can take hours to reach everybody.

## HTTP status codes

Codes that start with 4 mean that the request was wrong: 401 for a missing sign-in, 403 for no permission, 404 for a page that does not exist, 429 for too many requests. Codes that start with 5 mean that the server failed, so there is nothing the visitor can fix.

## HTTPS

HTTPS encrypts the traffic with TLS. A certificate proves that the server really belongs to the domain. Public-key cryptography is used only to agree on a shared key, because it would be too slow for the whole conversation.

## Home routers

With NAT, all the devices in a home share a single public address. The router remembers which device asked for what and hands out the replies.

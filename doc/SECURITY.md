# Threat model: the board's radio and setup interfaces

The board is a local accessory. Its wireless and setup interfaces are open by
design today, for easy pairing and setup. This page says what is open, to
whom, and what each opening allows, so nobody mistakes any of it for
authentication. It also lists the choices for closing them.

This table preserves the open-interface findings from the 29 November 2026
audit (finding 6) and reflects the current optional MMO WebSocket client. The
pairing, hotspot and local setup interfaces remain open; the choices at the
end are still project decisions.

## What is reachable, by whom

| interface | reachable by | what it allows | what protects it now |
|---|---|---|---|
| ESP-NOW wireless cable (`peer_espnow_esp32s3.c`, `gbl_peer.c`) | any 2.4 GHz radio within range | pairing, while the cable is unlocked; a locked cable's traffic, if the attacker forges the locked peer's MAC | **Unencrypted** (`encrypt = false`). Datagrams carry a CRC-16, a mode, an epoch and a nonce: these catch mistakes, not an attacker, who can build valid ones. A locked cable drops other MACs, but MACs can be forged. |
| Setup hotspot (`net_esp32s3.c`, `wifi_cfg.c`) | anyone in Wi-Fi range | joining the board's network | **Open** unless a hotspot password is set |
| `/save` (setup page) | anyone on the board's network: the hotspot, or the LAN it has joined | changing Wi-Fi credentials, the hotspot password, Celio, and the optional MMO WebSocket endpoint | nothing: no login, no confirmation on the board |
| MMO raw WebSocket client (`mmo_ws_esp32s3.c`) | the configured remote endpoint, over Wi-Fi | receives player-state frames and sends commands/positions to the relay | WSS validates/encrypts the server connection when configured; the MMO v1 protocol has no application authentication or player identity proof |
| `/gblink` WebSocket | anyone on the board's network | being the GB-Link host: driving the link and reading the game's traffic | nothing: the newest host takes over (`src/ws_owner.h`) |
| USB | whoever plugs in | everything the USB protocol does, firmware update included | physical access |

## What an attacker could do

- **Nearby, with a 2.4 GHz radio:**
  - pair with a board whose cable is unlocked;
  - inject or replay link traffic into a locked cable, by forging its peer's
    MAC;
  - read link traffic.

  At worst, this disturbs or alters a link session: a trade, a battle, MMO
  positions.
- **On the board's network:**
  - repoint the Celio or optional MMO server endpoint, so online sessions or
    shared-world traffic go through a server the attacker runs;
  - change the Wi-Fi settings, which locks the owner out until they reset them;
  - take over `/gblink` from the owner's host.
- **At a configured MMO endpoint:** transport TLS protects the connection
  when `wss://` is used, but the v1 application protocol does not authenticate
  a player or bind a connection to an account. The endpoint must not treat a
  received `MN_HELLO` or player state as an authenticated identity.
- **The development WebSocket gateway** (`qemu/mmo_ws_server.py`) binds to
  loopback by default, but has no app authentication or persistence. Do not
  bind it to a public interface or expose it through a reverse proxy as a
  production service.
- **Not exposed over the air:** the cartridge's save and the microSD card's
  files. The Save Tool runs only from the board's own buttons. No network
  interface reads or writes them.

## Choices for closing them

Each is a design decision, not yet taken:

1. **Pairing by a physical action.** An ESP-NOW peer is accepted only while
   "Pair" is held or chosen on both boards. Then a shared key is set up for an
   encrypted ESP-NOW peer (`esp_now_peer_info_t.encrypt`, with an LMK), which
   stops strangers reading or forging traffic. ESP-NOW encrypts only up to its
   per-device limit of encrypted peers: enough for one cable.
2. **A hotspot password made on the board.** Generate a random password at
   first boot, and show it on the screen and in the setup instructions, so the
   hotspot is never open by default.
3. **A setup window.** `/save` accepts changes only for a few minutes after
   "Setup" is chosen on the board, or only with a code shown on the screen.
4. **`/gblink` with a token.** The host presents a code shown on the board;
   takeover by a new host needs the same.

Choices 2 and 3 cost little and close the network side. Choice 1 needs both
boards updated together, because it changes the pairing protocol.

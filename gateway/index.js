const {
  default: makeWASocket,
  useMultiFileAuthState,
  DisconnectReason,
  fetchLatestBaileysVersion,
} = require("@whiskeysockets/baileys");
const qrcode = require("qrcode");
const express = require("express");

const PYTHON_BACKEND = process.env.PYTHON_BACKEND || "http://localhost:8000";
const PORT = process.env.GATEWAY_PORT || 3000;

const app = express();
app.use(express.json());

let latestQR = null;
let isReady = false;
let sock = null;
const lidToPhone = {}; // lid/rawId → plain phone number

function resolveFrom(remoteJid) {
  const rawId = remoteJid.replace(/@.*$/, "");
  const resolved = lidToPhone[rawId] || rawId;
  if (resolved !== rawId) {
    console.log(`[gateway] lid ${rawId} → ${resolved}`);
  }
  return resolved;
}

async function startSocket() {
  const { state, saveCreds } = await useMultiFileAuthState("./session");
  const { version } = await fetchLatestBaileysVersion();

  sock = makeWASocket({ version, auth: state });

  sock.ev.on("creds.update", saveCreds);

  sock.ev.on("connection.update", async ({ connection, lastDisconnect, qr }) => {
    if (qr) {
      isReady = false;
      latestQR = await qrcode.toDataURL(qr);
      console.log("[gateway] QR ready — open http://localhost:" + PORT + "/qr");
    }
    if (connection === "open") {
      isReady = true;
      latestQR = null;
      console.log("[gateway] WhatsApp linked and ready");
    }
    if (connection === "close") {
      isReady = false;
      const shouldReconnect =
        lastDisconnect?.error?.output?.statusCode !== DisconnectReason.loggedOut;
      console.log("[gateway] connection closed, reconnect:", shouldReconnect);
      if (shouldReconnect) startSocket();
    }
  });

  sock.ev.on("messages.upsert", async ({ messages, type }) => {
    if (type !== "notify") return;

    for (const msg of messages) {
      if (msg.key.fromMe) continue;
      if (!msg.message) continue;

      const text =
        msg.message.conversation ||
        msg.message.extendedTextMessage?.text ||
        msg.message.ephemeralMessage?.message?.conversation ||
        null;

      if (!text) continue;

      console.log("[gateway] msg.key:", JSON.stringify(msg.key));
      // newer Baileys: key.senderPn or key.remoteJidAlt carries the phone number
      // when remoteJid is a @lid
      const phoneFromKey =
        (msg.key.senderPn || "").replace(/[:@].*$/, "") ||
        (msg.key.remoteJidAlt || "").replace(/[:@].*$/, "") ||
        (msg.key.participantPn || "").replace(/[:@].*$/, "") ||
        null;

      let from = resolveFrom(msg.key.remoteJid);
      if (phoneFromKey && /^\d+$/.test(phoneFromKey)) {
        from = phoneFromKey;
        const rawId = msg.key.remoteJid.replace(/@.*$/, "");
        lidToPhone[rawId] = phoneFromKey;
      }
      console.log(`[gateway] inbound jid=${msg.key.remoteJid} resolved=${from}: ${text}`);

      try {
        await fetch(`${PYTHON_BACKEND}/wa-inbound`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ from, text }),
        });
      } catch (err) {
        console.error("[gateway] failed to forward to python:", err.message);
      }
    }
  });
}

startSocket();

// ── HTTP API ──────────────────────────────────────────────────────────────────

app.get("/qr", (req, res) => {
  if (isReady) return res.send("<h2>WhatsApp is linked and ready ✓</h2>");
  if (!latestQR) return res.send("<h2>Waiting for QR… refresh in a moment.</h2>");
  res.send(`
    <h2>Scan with WhatsApp → Linked Devices → Link a Device</h2>
    <img src="${latestQR}" style="width:300px"/>
    <p><small>Refresh after scanning to confirm.</small></p>
  `);
});

app.get("/status", (req, res) => res.json({ ready: isReady }));


app.post("/send", async (req, res) => {
  const { to, text } = req.body;
  if (!to || !text) return res.status(400).json({ error: "to and text required" });
  if (!isReady) return res.status(503).json({ error: "client not ready" });

  try {
    let jid = `${to}@s.whatsapp.net`;
    const sent = await sock.sendMessage(jid, { text });
    // capture the actual JID WhatsApp used (may differ from what we sent to)
    const actualJid = sent?.key?.remoteJid;
    if (actualJid && actualJid !== jid) {
      const actualId = actualJid.replace(/@.*$/, "");
      lidToPhone[actualId] = to;
      console.log(`[gateway] mapped actual jid ${actualJid} → ${to}`);
    }
    res.json({ ok: true });
  } catch (err) {
    console.error("[gateway] send error:", err.message);
    res.status(500).json({ error: err.message });
  }
});

app.listen(PORT, () => console.log(`[gateway] HTTP listening on :${PORT}`));

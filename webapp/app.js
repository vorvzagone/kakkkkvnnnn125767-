/* unhappy spy admin panel: users -> chats -> dialog (Telegram Web-like) */
const tg = window.Telegram?.WebApp;
if (tg) { tg.ready(); tg.expand(); }
const INIT = tg?.initData || "";
const BOT_USERNAME = "@unhappyspybot";
const DEV_ADMIN_ID = "774260101";

const COLORS = ["#e17055", "#6c5ce7", "#00b894", "#e84393", "#0984e3", "#d63031"];
const $ = (id) => document.getElementById(id);
const avaColor = (id) => COLORS[Math.abs(id || 0) % COLORS.length];
const initials = (t) => (t || "?").trim().split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
const dt = (ts) => ts ? new Date(ts * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
const esc = (s) => (s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let state = { owner: null, chat: null, oldest: 0, screen: "users" };
let debounce = null;
const deb = (fn) => { clearTimeout(debounce); debounce = setTimeout(fn, 300); };

async function api(path) {
  const sep = path.includes("?") ? "&" : "?";
  const params = "_auth=" + encodeURIComponent(INIT) + "&dev=1";
  const headers = INIT ? {"X-Telegram-Init-Data": INIT} : {"X-Dev-Admin": DEV_ADMIN_ID};
  try {
    const url = path + sep + params;
    console.log("API:", url);
    const r = await fetch(url, { headers });
    console.log("API status:", r.status);
    if (r.status === 403) { document.body.innerHTML = "<p style='padding:20px'>⛔ Нет доступа.</p>"; throw new Error("forbidden"); }
    if (!r.ok) throw new Error("HTTP " + r.status);
    return await r.json();
  } catch (e) {
    console.error("API error:", e);
    return { ok: false, error: e.message, users: [], chats: [], messages: [], stats: {} };
  }
}

function show(name) {
  state.screen = name;
  for (const s of ["users", "chats", "dialog"]) $("screen-" + s).hidden = s !== name;
  $("back").hidden = name === "users";
}

$("back").onclick = () => {
  if (state.screen === "dialog") openChats(state.owner);
  else show("users");
};

// ---- stats ----
api("/api/stats").then((d) => {
  if (d.ok) { const s = d.stats; $("stats").textContent = `${s.owners} юзеров · ${s.messages} msgs`; }
}).catch(() => {});

// ---- screen 1: users ----
async function loadUsers() {
  const q = ($("q-users") || {}).value?.trim() || "";
  const d = await api("/api/users?q=" + encodeURIComponent(q));
  const box = $("users"); if (!box) return; box.innerHTML = "";
  for (const u of d.users || []) {
    const el = document.createElement("div");
    el.className = "row";
    el.innerHTML = `<div class="ava" style="background:${avaColor(u.user_id)}">${esc(initials(u.first_name || u.username))}</div>
      <div class="meta"><div class="name">${esc(u.first_name || "")} ${u.username ? esc("@" + u.username) : ""}</div>
      <div class="sub">id ${u.user_id} · чатов ${u.chats} · сообщений ${u.msgs} · ${u.is_enabled ? "🟢" : "🔴"}</div></div>`;
    el.onclick = () => openChats(u);
    box.appendChild(el);
  }
  if (!box.children.length) box.innerHTML = "<div class='sub'>Ничего не найдено</div>";
}
const qUsers = $("q-users"); if (qUsers) qUsers.oninput = () => deb(loadUsers);
loadUsers();

// ---- screen 2: chats ----
async function openChats(owner) {
  state.owner = owner; state.chat = null;
  const ownerCard = $("owner-card"); if (ownerCard) {
    ownerCard.innerHTML = `<div class="name">${esc(owner.first_name || "")} ${owner.username ? esc("@" + owner.username) : ""}</div>
      <div class="sub">id ${owner.user_id} · ${owner.is_enabled ? "активен" : "неактивен"} · бот ${BOT_USERNAME}</div>`;
  }
  const qChats = $("q-chats"); if (qChats) qChats.value = "";
  show("chats");
  await loadChats();
}
async function loadChats() {
  if (!state.owner) return;
  const q = ($("q-chats") || {}).value?.trim() || "";
  const d = await api(`/api/chats?owner_id=${state.owner.user_id}&q=` + encodeURIComponent(q));
  const box = $("chats"); if (!box) return; box.innerHTML = "";
  for (const c of d.chats || []) {
    const el = document.createElement("div");
    el.className = "row";
    el.innerHTML = `<div class="ava" style="background:${avaColor(c.chat_id)}">${esc(initials(c.title))}</div>
      <div class="meta"><div class="name">${esc(c.title)}</div>
      <div class="sub">${esc(c.username ? "@" + c.username : c.chat_type)} · ${c.msg_count} msgs</div></div>`;
    el.onclick = () => openDialog(c);
    box.appendChild(el);
  }
  if (!box.children.length) box.innerHTML = "<div class='sub'>Чатов пока нет</div>";
}
const qChats = $("q-chats"); if (qChats) qChats.oninput = () => deb(loadChats);

// ---- screen 3: dialog ----
async function openDialog(chat) {
  state.chat = chat; state.oldest = 0;
  const dialogHead = $("dialog-head"); if (dialogHead) {
    dialogHead.innerHTML = `<div class="name">${esc(chat.title)}</div>
      <div class="sub">${esc(chat.username ? "@" + chat.username : "")} · chat ${chat.chat_id}</div>`;
  }
  const qMsgs = $("q-msgs"); if (qMsgs) qMsgs.value = "";
  const dialog = $("dialog"); if (dialog) dialog.innerHTML = "";
  show("dialog");
  await loadDialog(false);
}
async function loadDialog(older) {
  if (!state.owner || !state.chat) return;
  const q = ($("q-msgs") || {}).value?.trim() || "";
  let url = `/api/messages?owner_id=${state.owner.user_id}&chat_id=${state.chat.chat_id}`;
  if (q) url += "&q=" + encodeURIComponent(q);
  else if (older && state.oldest) url += "&before=" + state.oldest;
  const d = await api(url);
  const box = $("dialog"); if (!box) return;
  if (!q && !older) box.innerHTML = "";
  const msgs = d.messages || [];
  if (older && msgs.length) {
    const frag = msgs.map(renderMsg).join("");
    box.insertAdjacentHTML("afterbegin", frag);
    state.oldest = msgs[0].message_id;
  } else if (!older) {
    box.innerHTML = msgs.map(renderMsg).join("") || "<div class='sub'>Сообщений пока нет — они появятся после подключения бота</div>";
    if (msgs.length) state.oldest = msgs[0].message_id;
    box.scrollTop = box.scrollHeight;
  } else if (q) {
    box.innerHTML = msgs.map(renderMsg).join("") || "<div class='sub'>Ничего не найдено</div>";
  }
}
function renderMsg(m) {
  const body = esc(m.text || (m.media_type ? `[${m.media_type}]` : "(без текста)"));
  const media = m.file_id ? `<div class="media">📎 ${esc(m.media_type)} — file_id: <code>${esc(m.file_id.slice(0, 24))}…</code></div>` : "";
  const flags = `${m.is_edited ? " ✏️отредактировано" : ""}${m.is_deleted ? " 🗑удалено" : ""}`;
  return `<div class="bubble ${m.is_outgoing ? "out" : ""} ${m.is_deleted ? "deleted" : ""}">
    <div class="from">${esc(m.from_name || "")}${m.from_username ? " @" + esc(m.from_username) : ""}</div>
    <div class="txt">${body}</div>${media}
    <div class="time">${dt(m.date)}${flags ? ` <span class="flags">${flags}</span>` : ""}</div></div>`;
}
const moreBtn = $("more"); if (moreBtn) moreBtn.onclick = () => loadDialog(true);
const qMsgs = $("q-msgs"); if (qMsgs) qMsgs.oninput = () => deb(() => loadDialog(false));
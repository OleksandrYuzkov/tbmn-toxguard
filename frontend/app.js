const { ethers } = window;
const $ = (s, el = document) => el.querySelector(s);
const STATES = ["None", "Pending", "Published", "Hidden", "UnderAppeal", "Restored", "HiddenFinal"];
const STATE_UA = { Pending: "очікує модель", Published: "опубліковано", Hidden: "приховано моделлю", UnderAppeal: "на апеляції", Restored: "відновлено журі", HiddenFinal: "приховано остаточно" };
const APPEAL = ["None", "Open", "Restored", "Upheld"];
const LABELS = ["toxic", "severe_toxic", "obscene", "threat", "insult", "identity_hate"];
const ERRORS = {
  NotAuthor: "Оскаржити рішення може лише автор допису.",
  AppealExists: "Апеляцію на цей допис уже подано.",
  NotHidden: "Допис не приховано, оскаржувати нічого.",
  AppealWindowClosed: "Строк подання апеляції (7 днів) минув.",
  StakeMismatch: "Сума застави має точно дорівнювати встановленій.",
  WrongPhase: "Зараз інша фаза апеляції.",
  NotJuror: "Ви не присяжний або ваша застава менша за потрібну.",
  AuthorCannotVote: "Автор не може голосувати у власній справі.",
  EmptyCommitment: "Порожній хеш голосу.",
  AlreadyCommitted: "Ви вже проголосували в цій справі.",
  NotSelected: "Вас не обрано жеребом у цю справу.",
  NotEnoughJurors: "У пулі замало присяжних для кворуму, апеляцію поки не можна подати.",
  NotCommitted: "Ви не голосували на фазі commit.",
  AlreadyRevealed: "Голос уже розкрито.",
  BadReveal: "Голос не збігається з хешем: інша сіль або інший вибір.",
  LowReputation: "Замала репутація для участі в журі.",
  BondTooLow: "Застава присяжного замала.",
  JurorBusy: "Ви берете участь у справах, вийти поки не можна.",
  NothingToWithdraw: "Немає коштів для виведення.",
  AccessControlUnauthorizedAccount: "У вашої адреси немає потрібної ролі.",
  EnforcedPause: "Контракт зупинено адміністратором.",
  ExpectedPause: "Контракт не на паузі.",
  EmptyHash: "Порожній хеш тексту.",
  UnknownPost: "Такого допису немає.",
  BadTransition: "Недопустима зміна стану допису.",
  ModelExists: "Модель з таким ідентифікатором уже зареєстрована.",
  BadThreshold: "Поріг має бути від 1 до 9999 б.п.",
  UnknownModel: "Модель не зареєстрована або вимкнена.",
  NotPending: "Рішення щодо допису вже ухвалено.",
  HashMismatch: "Хеш тексту не збігається з ланцюгом.",
  NotOracle: "Адреса не є оракулом.",
  ZeroAddress: "Нульова адреса.",
  AppealClosed: "Справу вже закрито.",
  UnknownAppeal: "Такої апеляції немає.",
  AppealWindowOpen: "Строк апеляції ще не минув.",
};

const S = { cfg: null, read: null, signer: null, me: null, roles: [], c: {}, w: {}, mode: null, iface: [] };

function short(x, n = 6) { return x ? `${x.slice(0, n)}...${x.slice(-4)}` : ""; }
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function pct(bps) { return (Number(bps) / 100).toFixed(1) + " %"; }
function eth(v) { return ethers.formatEther(v) + " ETH"; }
function txLink(h) {
  if (!h) return "";
  return S.cfg.explorer ? `<a class="mono" target="_blank" href="${S.cfg.explorer}/tx/${h}">${short(h, 10)}</a>` : `<span class="mono" title="${h}">${h}</span>`;
}
function badge(state) { return `<span class="badge s-${state}">${STATE_UA[state] || state}</span>`; }

function toast(html, kind = "", ms = 4000) {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.innerHTML = html;
  el.onclick = () => el.remove();
  $("#toasts").prepend(el);
  if (ms) setTimeout(() => el.remove(), ms);
  return el;
}

async function api(path, opts = {}) {
  const r = await fetch("/api" + path, { headers: { "content-type": "application/json" }, ...opts });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = body.detail;
    throw new Error(Array.isArray(d) ? d.map((x) => x.msg).join("; ") : d || r.statusText);
  }
  return body;
}

function decodeError(e) {
  if (e?.code === "ACTION_REJECTED" || e?.info?.error?.code === 4001) return "Транзакцію скасовано в гаманці.";
  if (e?.code === "INSUFFICIENT_FUNDS") return "Недостатньо ETH для оплати.";
  let rev = e?.revert;
  const data = e?.data || e?.info?.error?.data?.data || e?.info?.error?.data || e?.error?.data;
  if (!rev && typeof data === "string") {
    for (const i of S.iface) {
      try { const p = i.parseError(data); if (p) { rev = { name: p.name, args: p.args }; break; } } catch (_) {}
    }
  }
  if (rev?.name) {
    const args = rev.args ? Array.from(rev.args).map((a) => (typeof a === "bigint" ? a.toString() : String(a))) : [];
    return `${ERRORS[rev.name] || rev.name} <span class="muted mono">(${rev.name}${args.length ? ": " + esc(args.join(", ")) : ""})</span>`;
  }
  return esc(e?.shortMessage || e?.message || String(e));
}

async function tx(label, fn) {
  if (!S.signer) { toast("Спершу підключіть гаманець.", "bad"); return null; }
  const t = toast(`<b>${label}</b><br>Підтвердіть транзакцію в гаманці...`, "", 0);
  try {
    const sent = await fn();
    t.innerHTML = `<b>${label}</b><br>Надіслано: ${txLink(sent.hash)}<br><span class="muted">очікую підтвердження...</span>`;
    const rc = await sent.wait();
    t.className = "toast ok";
    t.innerHTML = `<b>${label}</b> підтверджено<br>tx ${txLink(rc.hash)}<br><span class="muted">блок ${rc.blockNumber}, газ ${rc.gasUsed}</span>`;
    setTimeout(() => t.remove(), 15000);
    return rc;
  } catch (e) {
    t.className = "toast bad";
    t.innerHTML = `<b>${label}</b>: помилка<br>${decodeError(e)}`;
    setTimeout(() => t.remove(), 20000);
    return null;
  }
}

function bind() {
  const mk = (name, runner) => new ethers.Contract(S.cfg.addresses[name], S.cfg.abi[name], runner);
  S.c = { registry: mk("PostRegistry", S.read), engine: mk("ModerationEngine", S.read), court: mk("AppealCourt", S.read) };
  S.w = S.signer ? { registry: mk("PostRegistry", S.signer), engine: mk("ModerationEngine", S.signer), court: mk("AppealCourt", S.signer) } : {};
}

async function detectRoles() {
  S.roles = [];
  if (!S.me) return;
  const admin = ethers.ZeroHash;
  const [isAdmin, isOracle, isPauser, juror] = await Promise.all([
    S.c.engine.hasRole(admin, S.me),
    S.c.engine.hasRole(await S.c.engine.ORACLE_ROLE(), S.me),
    S.c.engine.hasRole(await S.c.engine.PAUSER_ROLE(), S.me),
    S.c.court.jurors(S.me),
  ]);
  if (isAdmin) S.roles.push("адміністратор");
  if (isPauser) S.roles.push("пауза");
  if (isOracle) S.roles.push("оракул");
  if (juror.active) S.roles.push("присяжний");
  S.roles.push("автор");
}

async function setSigner(signer, mode) {
  S.signer = signer;
  S.me = signer ? await signer.getAddress() : null;
  S.mode = mode;
  bind();
  await detectRoles();
  $("#me").textContent = S.me ? short(S.me) : "";
  $("#me").title = S.me || "";
  $("#roles").innerHTML = S.roles.map((r) => `<span class="badge role">${r}</span>`).join("");
  renderNav();
  route();
}

async function connectMetaMask() {
  if (!window.ethereum) { toast("MetaMask не знайдено. Встановіть розширення або оберіть тестовий акаунт локальної мережі.", "bad"); return; }
  try {
    await window.ethereum.request({ method: "eth_requestAccounts" });
    const want = "0x" + S.cfg.chainId.toString(16);
    const have = await window.ethereum.request({ method: "eth_chainId" });
    if (have !== want) {
      try {
        await window.ethereum.request({ method: "wallet_switchEthereumChain", params: [{ chainId: want }] });
      } catch (e) {
        if (e.code === 4902 && S.cfg.devAccounts) {
          await window.ethereum.request({ method: "wallet_addEthereumChain", params: [{ chainId: want, chainName: "Hardhat local", rpcUrls: [S.cfg.rpcUrl], nativeCurrency: { name: "ETH", symbol: "ETH", decimals: 18 } }] });
        } else {
          throw new Error(`Гаманець у мережі ${parseInt(have, 16)}, потрібна ${S.cfg.chainId} (${S.cfg.network}).`);
        }
      }
    }
    const bp = new ethers.BrowserProvider(window.ethereum);
    await setSigner(await bp.getSigner(), "metamask");
    window.ethereum.on?.("accountsChanged", () => location.reload());
    window.ethereum.on?.("chainChanged", () => location.reload());
  } catch (e) {
    toast(decodeError(e), "bad");
  }
}

async function setupDevAccounts() {
  if (!S.cfg.devAccounts) return;
  const sel = $("#devAccount");
  const accs = await S.read.listAccounts();
  const names = ["адмін", "оракул", "автор", "присяжний 1", "присяжний 2", "присяжний 3", "присяжний 4", "присяжний 5"];
  sel.innerHTML = `<option value="">тестовий акаунт...</option>` + accs.slice(0, 10).map((a, i) => `<option value="${i}">#${i} ${names[i] || ""} ${short(a.address)}</option>`).join("");
  sel.hidden = false;
  sel.onchange = async () => {
    if (sel.value === "") return setSigner(null, null);
    localStorage.setItem("devAccount", sel.value);
    await setSigner(await S.read.getSigner(Number(sel.value)), "dev");
  };
  const saved = localStorage.getItem("devAccount");
  if (saved !== null && saved !== "") { sel.value = saved; await setSigner(await S.read.getSigner(Number(saved)), "dev"); }
}

const TABS = [
  ["feed", "Стрічка", () => true],
  ["mine", "Мої дописи", () => !!S.me],
  ["jury", "Журі", () => !!S.me],
  ["audit", "Аудит", () => true],
  ["monitor", "Моніторинг", () => true],
  ["admin", "Адміністрування", () => S.roles.includes("адміністратор") || S.roles.includes("пауза")],
];

function renderNav() {
  const cur = (location.hash.slice(2) || "feed").split("/")[0];
  $("#nav").innerHTML = TABS.filter((t) => t[2]()).map(([k, n]) => `<a href="#/${k}" class="${cur === k ? "active" : ""}">${n}</a>`).join("");
}

async function route() {
  renderNav();
  const [page, arg] = (location.hash.slice(2) || "feed").split("/");
  const v = $("#view");
  if (!S.me && ["mine", "jury", "admin"].includes(page)) {
    v.innerHTML = `<div class="card muted">Щоб відкрити цю сторінку, оберіть тестовий акаунт угорі праворуч або підключіть MetaMask.</div>`;
    return;
  }
  try {
    if (page === "post") return await viewPost(v, Number(arg));
    if (page === "mine") return await viewFeed(v, S.me);
    if (page === "jury") return await viewJury(v);
    if (page === "audit") return await viewAudit(v);
    if (page === "monitor") return await viewMonitor(v);
    if (page === "admin") return await viewAdmin(v);
    return await viewFeed(v);
  } catch (e) {
    v.innerHTML = `<div class="card bad">Помилка: ${decodeError(e)}</div>`;
  }
}

async function viewFeed(v, author) {
  const data = await api(`/posts?limit=50${author ? "&author=" + author : ""}`);
  const form = S.me ? `
    <div class="card"><h2>Новий допис</h2>
      <textarea id="text" maxlength="5000" placeholder="Текст англійською (модель навчена на Jigsaw)"></textarea>
      <div class="row" style="margin-top:8px"><button id="publish">Опублікувати</button>
      <span class="muted">Текст зберігається поза ланцюгом, у контракт іде лише keccak256(сіль || текст).</span></div>
    </div>` : `<div class="card muted">Підключіть гаманець, щоб публікувати.</div>`;
  v.innerHTML = form + `<div class="card"><h2>${author ? "Мої дописи" : "Стрічка"} <span class="muted">(${data.total})</span></h2>
    ${data.items.map(postRow).join("") || '<p class="muted">Поки порожньо.</p>'}</div>`;
  if (S.me) $("#publish").onclick = publish;
  v.querySelectorAll(".hidden-text").forEach((el) => (el.onclick = () => el.classList.remove("hidden-text")));
}

function postRow(p) {
  const st = p.chain?.state || "?";
  const d = p.decision;
  const hide = ["Hidden", "HiddenFinal", "UnderAppeal"].includes(st);
  return `<div class="post"><div class="row"><a href="#/post/${p.postId}">#${p.postId}</a> ${badge(st)}
    ${d ? `<span class="muted">токсичність ${pct(d.scoreBps)}</span>` : ""}
    <span class="muted mono">${short(p.author)}</span></div>
    <div class="${hide ? "hidden-text" : ""}" title="${hide ? "натисніть, щоб показати" : ""}">${esc(p.text)}</div></div>`;
}

async function publish() {
  const text = $("#text").value;
  if (!text.trim()) return toast("Текст порожній.", "bad");
  let rec;
  try { rec = await api("/posts", { method: "POST", body: JSON.stringify({ text, author: S.me }) }); }
  catch (e) { return toast("Сховище відхилило текст: " + esc(e.message), "bad"); }
  const rc = await tx("Публікація допису", () => S.w.registry.createPost(rec.contentHash, rec.ref));
  if (!rc) return;
  const ev = rc.logs.map((l) => { try { return S.c.registry.interface.parseLog(l); } catch (_) { return null; } }).find((x) => x?.name === "PostCreated");
  const postId = Number(ev.args.postId);
  await api(`/posts/${rec.id}/link`, { method: "POST", body: JSON.stringify({ postId, txHash: rc.hash }) });
  toast(`Допис #${postId} створено, чекаємо рішення моделі...`, "info");
  location.hash = `#/post/${postId}`;
}

async function viewPost(v, id) {
  const p = await api(`/posts/${id}`);
  const onchain = await S.c.registry.getPost(id);
  const st = STATES[Number(onchain.state)];
  const d = p.decision;
  const model = S.cfg.model;
  const thr = d ? Number((await S.c.engine.models(d.modelId)).thresholdBps) : null;
  let appeal = null;
  const aid = Number(await S.c.court.appealOfPost(id));
  if (aid) appeal = { id: aid, ...(await S.c.court.getAppeal(aid)).toObject() };
  const isAuthor = S.me && S.me.toLowerCase() === onchain.author.toLowerCase();
  const rejected = p.oracleLog.find((l) => l.action === "reject");
  v.innerHTML = `
  <div class="card"><div class="row"><h2 style="margin:0">Допис #${id}</h2> ${badge(st)}</div>
    <p style="white-space:pre-wrap">${esc(p.text)}</p>
    <div class="muted">Автор <span class="mono">${onchain.author}</span>, транзакція створення ${txLink(p.txHash)}</div>
  </div>
  <div class="grid2">
    <div class="card"><h3>Рішення моделі</h3>${d ? `
      <div class="row"><b class="${d.toxic ? "bad" : "ok"}">${d.toxic ? "Токсичний, приховано" : "Нетоксичний, опубліковано"}</b>
      ${d.overturned ? '<span class="badge s-Restored">скасовано журі</span>' : ""}</div>
      <p>Упевненість (ймовірність токсичності): <b>${pct(d.scoreBps)}</b>, поріг моделі ${pct(thr)}</p>
      <div class="bar ${d.toxic ? "tox" : ""}"><div style="width:${d.scoreBps / 100}%"></div></div>
      <p>Мітки: ${d.labels.length ? d.labels.map((l) => `<span class="badge">${l}</span>`).join(" ") : '<span class="muted">немає</span>'}</p>
      <table><tr><th>Версія моделі</th><td class="mono" title="${d.modelId}">${short(d.modelId, 10)} ${model && model.modelId.toLowerCase() === d.modelId.toLowerCase() ? `<span class="muted">(${model.name} ${model.version})</span>` : ""}</td></tr>
      <tr><th>Хеш входу</th><td class="mono" title="${d.inputHash}">${short(d.inputHash, 10)} ${d.inputHash === p.contentHash ? '<span class="ok">= хеш допису</span>' : '<span class="bad">не збігається</span>'}</td></tr>
      <tr><th>Оракул</th><td class="mono">${short(d.oracle)}</td></tr>
      <tr><th>Транзакція рішення</th><td>${txLink(d.tx)}</td></tr></table>
      <h3 style="margin-top:12px">Головні чинники (LIME)</h3><div id="factors" class="muted">обчислюю...</div>`
      : rejected ? `<p class="bad">Оракул відмовився оцінювати: ${esc(rejected.detail.reason)}</p>` : `<p class="muted">Модель ще не оцінила допис. Сторінка оновиться автоматично.</p>`}
    </div>
    <div class="card"><h3>Цілісність тексту</h3>
      <p class="muted">Браузер сам рахує keccak256(сіль || текст) з того, що віддало сховище, і порівнює з хешем у контракті.</p>
      <button id="verify" class="secondary">Перевірити цілісність</button><div id="verifyOut" style="margin-top:8px"></div>
      <h3 style="margin-top:16px">Апеляція</h3><div id="appeal"></div>
      <h3 style="margin-top:16px">Журнал оракула</h3>
      ${p.oracleLog.length ? `<table>${p.oracleLog.map((l) => `<tr><td>${l.action}</td><td>${txLink(l.tx)}</td><td class="muted">${esc(l.detail.reason || "")}</td></tr>`).join("")}</table>` : '<p class="muted">записів немає</p>'}
    </div>
  </div>`;
  $("#verify").onclick = async () => {
    const local = ethers.solidityPackedKeccak256(["bytes32", "string"], [p.salt, p.text]);
    const chainHash = (await S.c.registry.getPost(id)).contentHash;
    const ok = local === chainHash;
    $("#verifyOut").innerHTML = `<div class="${ok ? "ok" : "bad"}">${ok ? "Текст не змінювався" : "Текст підмінено: хеш не збігається з ланцюгом"}</div>
      <div class="mono muted">обчислено ${short(local, 12)}<br>у ланцюгу ${short(chainHash, 12)}</div>`;
  };
  if (d) api(`/posts/${id}/explain`).then((x) => {
    const max = Math.max(...x.factors.map((f) => Math.abs(f.weight)), 0.01);
    $("#factors").innerHTML = x.factors.length ? x.factors.map((f) => `<div class="factor"><span class="mono">${esc(f.word)}</span>
      <div class="bar ${f.weight > 0 ? "tox" : ""}"><div style="width:${(Math.abs(f.weight) / max) * 100}%"></div></div>
      <span class="${f.weight > 0 ? "bad" : "ok"}">${f.weight > 0 ? "+" : ""}${f.weight.toFixed(2)}</span></div>`).join("") + `<p class="muted">+ підвищує ймовірність токсичності, - знижує</p>` : "суттєвих чинників немає";
  }).catch((e) => ($("#factors").textContent = "пояснення недоступне: " + e.message));
  renderAppeal(id, st, appeal, isAuthor);
  if (!d && !rejected) setTimeout(() => location.hash === `#/post/${id}` && route(), 3000);
}

async function chainNow() { return Number((await S.read.getBlock("latest")).timestamp); }

async function renderAppeal(id, st, a, isAuthor) {
  const el = $("#appeal");
  const P = S.cfg.params;
  if (!a) {
    if (st !== "Hidden") { el.innerHTML = '<p class="muted">Оскаржити можна лише приховані моделлю дописи.</p>'; return; }
    const dl = Number(await S.c.registry.appealDeadline(id));
    el.innerHTML = `<p>Строк подання до ${new Date(dl * 1000).toLocaleString()}. Застава ${eth(P.appealStake)}.</p>
      ${isAuthor ? '<button id="openAppeal">Подати апеляцію</button>' : '<p class="muted">Подати може лише автор.</p>'}`;
    if (isAuthor) $("#openAppeal").onclick = async () => (await tx("Подання апеляції", () => S.w.court.openAppeal(id, { value: P.appealStake }))) && route();
    return;
  }
  const now = await chainNow();
  const phase = APPEAL[Number(a.state)] !== "Open" ? "закрито" : now < Number(a.commitEnd) ? "commit" : now < Number(a.revealEnd) ? "reveal" : "очікує resolve";
  el.innerHTML = `<p>Справа #${a.id}: <b>${APPEAL[Number(a.state)] === "Open" ? "відкрита" : APPEAL[Number(a.state)] === "Restored" ? "автор виграв, допис відновлено" : "рішення моделі залишено"}</b>, фаза <b>${phase}</b></p>
    ${APPEAL[Number(a.state)] !== "Open" && APPEAL[Number(a.state)] !== "Restored" && Number(a.restoreVotes) + Number(a.upholdVotes) < Number(P.quorum)
      ? `<p class="bad">Журі не ухвалило рішення за всі раунди (останній: розкрито ${Number(a.restoreVotes) + Number(a.upholdVotes)} голосів при кворумі ${P.quorum} або нічия), тому рішення моделі залишилось, а заставу повернуто автору. Присяжні, що не розкрили голос, втратили частину застави.</p>` : ""}
    <p class="muted">commit до ${new Date(Number(a.commitEnd) * 1000).toLocaleTimeString()}, reveal до ${new Date(Number(a.revealEnd) * 1000).toLocaleTimeString()} (час ланцюга)<br>
    Голоси: ${phase === "commit" ? "приховані до етапу reveal" : `за автора ${a.restoreVotes}, проти ${a.upholdVotes}`}. Журі за жеребом: ${(await S.c.court.getJurors(a.id)).map((x) => x.slice(0, 8)).join(", ")}</p>
    <div class="row"><a href="#/jury">До панелі журі</a>
    ${phase === "очікує resolve" ? '<button id="resolve">Завершити справу</button>' : ""}</div>`;
  if (phase === "очікує resolve") $("#resolve").onclick = async () => (await tx("Завершення справи", () => S.w.court.resolve(a.id))) && route();
}

function voteKey(aid, round) { return `vote:${S.cfg.chainId}:${S.cfg.addresses.AppealCourt}:${aid}:${round}:${S.me}`.toLowerCase(); }

async function viewJury(v) {
  const P = S.cfg.params;
  const j = await S.c.court.jurors(S.me);
  const credit = await S.c.court.credit(S.me);
  const evs = await S.c.court.queryFilter(S.c.court.filters.AppealOpened(), S.cfg.startBlock ?? 0);
  const now = await chainNow();
  const rows = [];
  let short_ = 0;
  for (const e of evs.reverse()) {
    const aid = Number(e.args.appealId);
    const a = (await S.c.court.getAppeal(aid)).toObject();
    const vote = await S.c.court.getVote(aid, S.me);
    const st = APPEAL[Number(a.state)];
    const phase = st !== "Open" ? st : now < Number(a.commitEnd) ? "commit" : now < Number(a.revealEnd) ? "reveal" : "resolve";
    const round = Number(await S.c.court.roundOf(aid));
    const saved = JSON.parse(localStorage.getItem(voteKey(aid, round)) || "null");
    const mine = await S.c.court.selected(aid, S.me);
    let act = "";
    if (st === "Open" && !mine && phase !== "resolve") act = '<span class="muted">не обрано жеребом</span>';
    else if (phase === "commit" && vote.commitment === ethers.ZeroHash)
      act = `<button data-c="${aid}" data-r="1">За автора</button> <button class="secondary" data-c="${aid}" data-r="0">За модель</button>`;
    else if (phase === "reveal" && vote.commitment !== ethers.ZeroHash && !vote.revealed)
      act = saved ? `<button data-rv="${aid}">Розкрити голос</button>` : '<span class="bad">сіль втрачено, розкрити неможливо</span>';
    else if (phase === "resolve") act = `<button data-rs="${aid}">Завершити</button>`;
    else if (vote.commitment !== ethers.ZeroHash) act = `<span class="muted">голос ${vote.revealed ? "розкрито" : "прихований"}${saved ? `: ${saved.restore ? "за автора" : "за модель"}` : ""}</span>`;
    const opened = Number(a.restoreVotes) + Number(a.upholdVotes);
    if (phase === "reveal" && opened < Number(P.quorum)) short_ = Math.max(short_, Number(P.quorum) - opened);
    const ph = (phase === "reveal" ? `reveal (розкрито ${opened}, кворум ${P.quorum})` : phase) + (round ? `, раунд ${round + 1}` : "");
    rows.push(`<tr><td>#${aid}</td><td><a href="#/post/${a.postId}">допис #${a.postId}</a></td><td>${ph}</td><td>${phase === "commit" ? "приховано" : `${a.restoreVotes}:${a.upholdVotes}`}</td><td>${act}</td></tr>`);
  }
  v.innerHTML = `<div class="grid2"><div class="card"><h2>Мій статус</h2>
    <p>${j.active ? `Присяжний, застава ${eth(j.bond)}, справ у роботі ${j.activeCases}` : `Ще не присяжний. Застава ${eth(P.jurorBond)}.`}</p>
    <div class="row">${j.active ? '<button id="leave" class="secondary">Вийти з журі</button>' : '<button id="join">Стати присяжним</button>'}</div></div>
    <div class="card"><h2>Мої кошти в контракті</h2><p>До виведення: <b>${eth(credit)}</b></p>
    <button id="withdraw" ${credit === 0n ? "disabled" : ""}>Вивести</button>
    ${S.cfg.devAccounts ? '<p class="muted" style="margin-top:12px">Локальна мережа: <button id="warp" class="secondary">+1 фаза часу</button></p>' : ""}</div></div>
    <div class="card"><h2>Апеляції</h2><p class="muted">Голос надсилається хешем keccak256(appealId, вибір, сіль, адреса); сіль зберігається в цьому браузері до фази reveal.</p>
    <table><tr><th>Справа</th><th>Допис</th><th>Фаза</th><th>За:проти</th><th></th></tr>${rows.join("") || '<tr><td colspan="5" class="muted">апеляцій немає</td></tr>'}</table></div>`;
  $("#join") && ($("#join").onclick = async () => (await tx("Вступ до журі", () => S.w.court.joinJury({ value: P.jurorBond }))) && setSigner(S.signer, S.mode));
  $("#leave") && ($("#leave").onclick = async () => (await tx("Вихід з журі", () => S.w.court.leaveJury())) && setSigner(S.signer, S.mode));
  $("#withdraw").onclick = async () => (await tx("Виведення коштів", () => S.w.court.withdraw())) && route();
  $("#warp") && ($("#warp").onclick = async () => {
    if (short_ && !confirm(`Розкрито менше голосів, ніж потрібно для кворуму (бракує ${short_}). Якщо перемотати час зараз, буде тягнутися нове журі (до 3 раундів), а ті, хто не розкрив голос, втратять частину застави. Перемотати?`)) return; await S.read.send("evm_increaseTime", [Number(P.commitPeriod)]); await S.read.send("evm_mine", []); toast("Час локального ланцюга зсунуто на одну фазу.", "info"); route(); });
  v.querySelectorAll("[data-c]").forEach((b) => (b.onclick = async () => {
    const aid = Number(b.dataset.c);
    const restore = b.dataset.r === "1";
    const salt = ethers.hexlify(ethers.randomBytes(32));
    const commitment = await S.c.court.commitmentOf(aid, restore, salt, S.me);
    localStorage.setItem(voteKey(aid, Number(await S.c.court.roundOf(aid))), JSON.stringify({ restore, salt }));
    (await tx(`Прихований голос у справі #${aid}`, () => S.w.court.commitVote(aid, commitment))) && route();
  }));
  v.querySelectorAll("[data-rv]").forEach((b) => (b.onclick = async () => {
    const aid = Number(b.dataset.rv);
    const s = JSON.parse(localStorage.getItem(voteKey(aid, Number(await S.c.court.roundOf(aid)))));
    (await tx(`Розкриття голосу у справі #${aid}`, () => S.w.court.revealVote(aid, s.restore, s.salt))) && route();
  }));
  v.querySelectorAll("[data-rs]").forEach((b) => (b.onclick = async () => (await tx(`Завершення справи #${b.dataset.rs}`, () => S.w.court.resolve(Number(b.dataset.rs)))) && route()));
}

async function viewAudit(v) {
  const from = S.cfg.startBlock ?? 0;
  const [decs, overs, regs] = await Promise.all([
    S.c.engine.queryFilter(S.c.engine.filters.DecisionRecorded(), from),
    S.c.engine.queryFilter(S.c.engine.filters.DecisionOverturned(), from),
    S.c.engine.queryFilter(S.c.engine.filters.ModelRegistered(), from),
  ]);
  const over = new Set(overs.map((e) => Number(e.args.postId)));
  const blocks = {};
  for (const e of decs) if (!blocks[e.blockNumber]) blocks[e.blockNumber] = (await e.getBlock()).timestamp;
  const models = [];
  for (const e of regs) {
    const m = await S.c.engine.models(e.args.modelId);
    models.push({ id: e.args.modelId, card: e.args.cardRef, thr: m.thresholdBps, active: m.active, n: m.decisions, hidden: m.hidden, over: m.overturned });
  }
  const name = (id) => (S.cfg.model && S.cfg.model.modelId.toLowerCase() === id.toLowerCase() ? `${S.cfg.model.name} ${S.cfg.model.version}` : models.find((m) => m.id === id)?.card.slice(0, 30) || "");
  v.innerHTML = `<div class="card"><h2>Моделі в реєстрі</h2><p class="muted">Дані прочитано безпосередньо з контракту ModerationEngine через RPC, без сервера ToxGuard.</p>
    <table><tr><th>Версія (modelId)</th><th>Опис</th><th>Поріг</th><th>Активна</th><th>Рішень</th><th>Приховано</th><th>Скасовано журі</th><th>Частка помилок</th></tr>
    ${models.map((m) => `<tr><td class="mono" title="${m.id}">${short(m.id, 10)}</td><td>${esc(m.card)}</td><td>${pct(m.thr)}</td><td>${m.active ? "так" : "ні"}</td><td>${m.n}</td><td>${m.hidden}</td><td>${m.over}</td><td>${m.hidden ? ((Number(m.over) / Number(m.hidden)) * 100).toFixed(1) + " %" : "-"}</td></tr>`).join("")}</table></div>
    <div class="card"><h2>Історія рішень <span class="muted">(${decs.length})</span></h2>
    <table><tr><th>Час</th><th>Допис</th><th>Модель</th><th>Оцінка</th><th>Мітки</th><th>Рішення</th><th>Транзакція</th></tr>
    ${decs.reverse().map((e) => { const a = e.args; const lab = LABELS.filter((_, i) => (Number(a.labels) >> i) & 1);
      return `<tr><td>${new Date(blocks[e.blockNumber] * 1000).toLocaleString()}</td><td><a href="#/post/${a.postId}">#${a.postId}</a></td>
      <td class="mono" title="${a.modelId}">${short(a.modelId, 8)} <span class="muted">${esc(name(a.modelId))}</span></td><td>${pct(a.scoreBps)}</td><td>${lab.join(", ")}</td>
      <td>${a.toxic ? '<span class="bad">приховано</span>' : '<span class="ok">опубліковано</span>'}${over.has(Number(a.postId)) ? ' <span class="badge s-Restored">скасовано</span>' : ""}</td><td>${txLink(e.transactionHash)}</td></tr>`; }).join("")}</table></div>`;
}

function drawBars(canvas, bins, a, b) {
  const ctx = canvas.getContext("2d");
  const W = (canvas.width = canvas.clientWidth * 2), H = (canvas.height = 440);
  ctx.scale(2, 2);
  const w = W / 2, h = H / 2, pad = 30, n = a.length, bw = (w - pad * 2) / n;
  const max = Math.max(...a, ...(b || [0]));
  ctx.font = "11px system-ui";
  ctx.fillStyle = "#667085";
  for (let i = 0; i < n; i++) {
    const x = pad + i * bw;
    ctx.fillStyle = "#9db2ee";
    ctx.fillRect(x + 2, h - pad - (a[i] / max) * (h - pad * 2), bw / 2 - 3, (a[i] / max) * (h - pad * 2));
    if (b) { ctx.fillStyle = "#b42318"; ctx.fillRect(x + bw / 2, h - pad - (b[i] / max) * (h - pad * 2), bw / 2 - 3, (b[i] / max) * (h - pad * 2)); }
    ctx.fillStyle = "#667085";
    ctx.fillText(bins[i], x, h - 12);
  }
  ctx.fillStyle = "#9db2ee"; ctx.fillRect(w - 190, 6, 10, 10); ctx.fillStyle = "#1d2330"; ctx.fillText("тестова вибірка", w - 175, 15);
  if (b) { ctx.fillStyle = "#b42318"; ctx.fillRect(w - 90, 6, 10, 10); ctx.fillStyle = "#1d2330"; ctx.fillText("останні", w - 75, 15); }
}

async function viewMonitor(v) {
  let dr = null;
  try { dr = await api("/drift?window=50"); } catch (e) { dr = { error: e.message }; }
  const log = await api("/oracle/log?limit=30");
  const lvl = { ok: ["ok", "дрейфу немає"], warn: ["warn", "помірний зсув"], alert: ["bad", "дрейф, потрібне перенавчання"], insufficient: ["muted", "замало рішень"] };
  v.innerHTML = `<div class="card"><h2>Дрейф оцінок моделі</h2>
    ${dr.error ? `<p class="muted">${esc(dr.error)}</p>` : `<p>PSI останніх ${Math.min(dr.n, dr.window)} рішень проти тестової вибірки: <b class="${lvl[dr.level][0]}">${dr.psi ?? "-"} (${lvl[dr.level][1]})</b>
    <span class="muted">межі: ${dr.thresholds.warn} попередження, ${dr.thresholds.alert} тривога; усього рішень ${dr.n}</span></p><canvas id="hist"></canvas>`}</div>
    <div class="card"><h2>Журнал оракула</h2><table><tr><th>Час</th><th>Допис</th><th>Дія</th><th>Деталі</th><th>Транзакція</th></tr>
    ${log.map((l) => `<tr><td>${new Date(l.at).toLocaleTimeString()}</td><td><a href="#/post/${l.postId}">#${l.postId}</a></td><td class="${l.action === "decision" ? "ok" : l.action === "reject" || l.action === "error" ? "bad" : ""}">${l.action}</td>
    <td class="muted">${esc(l.detail.reason || (l.detail.scoreBps !== undefined ? `score ${l.detail.scoreBps}, спроб ML ${l.detail.mlAttempts}, газ ${l.detail.gasUsed}` : ""))}</td><td>${txLink(l.tx)}</td></tr>`).join("")}</table></div>`;
  if (!dr.error && dr.current) drawBars($("#hist"), dr.bins.slice(0, -1).map((x) => x.toFixed(2)), dr.reference, dr.current);
  else if (!dr.error) drawBars($("#hist"), dr.bins.slice(0, -1).map((x) => x.toFixed(2)), dr.reference, null);
}

async function viewAdmin(v) {
  const m = S.cfg.model;
  const reg = m ? await S.c.engine.models(m.modelId) : null;
  const paused = await Promise.all([S.c.registry.paused(), S.c.engine.paused(), S.c.court.paused()]);
  v.innerHTML = `<div class="card"><h2>Модель</h2>${m ? `<table>
    <tr><th>Назва</th><td>${esc(m.name)} ${esc(m.version)}</td></tr><tr><th>modelId (sha256 файлу)</th><td class="mono">${m.modelId}</td></tr>
    <tr><th>Поріг для контракту</th><td>${m.contract_threshold_bps} б.п.</td></tr>
    <tr><th>Тест: PR AUC / F1 / recall / FPR</th><td>${m.metrics_test.pr_auc.toFixed(3)} / ${m.metrics_test.f1.toFixed(3)} / ${m.metrics_test.recall.toFixed(3)} / ${m.metrics_test.fpr.toFixed(3)}</td></tr>
    <tr><th>У реєстрі</th><td>${reg.registeredAt > 0n ? (reg.active ? '<span class="ok">зареєстрована, активна</span>' : "вимкнена") : '<span class="warn">не зареєстрована</span>'}</td></tr></table>
    <div class="row" style="margin-top:8px">${reg.registeredAt === 0n ? '<button id="regModel">Зареєструвати в контракті</button>' : reg.active ? '<button id="deact" class="danger">Вимкнути модель</button>' : ""}</div>` : '<p class="muted">Картки моделі немає</p>'}</div>
    <div class="card"><h2>Аварійна зупинка</h2><table>${["PostRegistry", "ModerationEngine", "AppealCourt"].map((n, i) => `<tr><td>${n}</td><td>${paused[i] ? '<span class="bad">на паузі</span>' : '<span class="ok">працює</span>'}</td>
    <td><button data-p="${i}" class="${paused[i] ? "" : "danger"}">${paused[i] ? "Зняти паузу" : "Пауза"}</button></td></tr>`).join("")}</table></div>
    <div class="card"><h2>Заміна оракула</h2><div class="row"><input id="oldO" placeholder="стара адреса" size="44"><input id="newO" placeholder="нова адреса" size="44"><button id="setO">Замінити</button></div></div>`;
  $("#regModel") && ($("#regModel").onclick = async () => (await tx("Реєстрація моделі", () => S.w.engine.registerModel(m.modelId, m.contract_threshold_bps, `model_card.json ${m.name} ${m.version}`))) && route());
  $("#deact") && ($("#deact").onclick = async () => (await tx("Вимкнення моделі", () => S.w.engine.deactivateModel(m.modelId))) && route());
  const ks = ["registry", "engine", "court"];
  v.querySelectorAll("[data-p]").forEach((b) => (b.onclick = async () => { const k = ks[b.dataset.p]; const p = paused[b.dataset.p];
    (await tx(`${p ? "Зняття паузи" : "Пауза"} ${k}`, () => (p ? S.w[k].unpause() : S.w[k].pause()))) && route(); }));
  $("#setO").onclick = async () => (await tx("Заміна оракула", () => S.w.engine.setOracle($("#oldO").value.trim(), $("#newO").value.trim()))) && route();
}

function listenEvents() {
  const from = { b: 0 };
  S.read.getBlockNumber().then((b) => (from.b = b));
  setInterval(async () => {
    try {
      const head = await S.read.getBlockNumber();
      if (head <= from.b) return;
      const [d, o, r] = await Promise.all([
        S.c.engine.queryFilter(S.c.engine.filters.DecisionRecorded(), from.b + 1, head),
        S.c.court.queryFilter(S.c.court.filters.AppealOpened(), from.b + 1, head),
        S.c.court.queryFilter(S.c.court.filters.AppealResolved(), from.b + 1, head),
      ]);
      from.b = head;
      for (const e of d) toast(`Модель оцінила допис <a href="#/post/${e.args.postId}">#${e.args.postId}</a>: ${pct(e.args.scoreBps)}, ${e.args.toxic ? "приховано" : "опубліковано"}`, "info");
      for (const e of o) toast(`Подано апеляцію #${e.args.appealId} на допис #${e.args.postId}. Присяжні, голосуйте.`, "info");
      for (const e of r) toast(`Справу #${e.args.appealId} завершено: ${e.args.restored ? "допис відновлено" : "рішення моделі залишено"} (${e.args.restoreVotes}:${e.args.upholdVotes})`, "info");
      if (d.length || r.length) { const cur = location.hash; if (cur.startsWith("#/post") || cur === "" || cur === "#/feed" || cur === "#/jury") route(); }
    } catch (_) {}
  }, 3000);
}

async function checkDrift() {
  try {
    const dr = await api("/drift?window=50");
    if (dr.level === "alert" || dr.level === "warn") {
      const b = $("#banner");
      b.hidden = false;
      b.className = dr.level === "warn" ? "warn" : "";
      b.innerHTML = `Моніторинг: PSI оцінок моделі ${dr.psi} (${dr.level === "alert" ? "дрейф, модель варто перенавчити" : "помірний зсув"}). <a href="#/monitor">Деталі</a>`;
    }
  } catch (_) {}
}

async function main() {
  try { S.cfg = await api("/config"); } catch (e) { $("#view").innerHTML = `<div class="card bad">Сервер недоступний або ланцюг не налаштовано: ${esc(e.message)}</div>`; return; }
  S.read = new ethers.JsonRpcProvider(S.cfg.rpcUrl, S.cfg.chainId, { staticNetwork: true });
  S.iface = Object.values(S.cfg.abi).map((a) => new ethers.Interface(a));
  try {
    const net = await S.read.getNetwork();
    $("#net").textContent = `${S.cfg.network} (${net.chainId})`;
    $("#net").className = Number(net.chainId) === S.cfg.chainId ? "badge s-Published" : "badge s-Hidden";
  } catch (e) { $("#net").textContent = "RPC недоступний"; $("#net").className = "badge s-Hidden"; }
  bind();
  $("#connect").onclick = connectMetaMask;
  await setupDevAccounts();
  window.addEventListener("hashchange", route);
  if (!S.me) route();
  listenEvents();
  checkDrift();
  setInterval(checkDrift, 30000);
}

main();
